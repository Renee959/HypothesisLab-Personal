// Identity comes exclusively from the managed Sites dispatch layer.
const MODEL='deepseek-flash';
const dayAt=t=>new Date(t+28800000).toISOString().slice(0,10);
const personalKeys=env=>Boolean(env.DB)&&env.PERSONAL_KEYS_DISABLED!=="true";
const maxDaily=env=>Math.min(8,/^[0-8]$/.test(env.DAILY_MAX||'')?Number(env.DAILY_MAX):8);
const maxSite=env=>/^(?:[0-9]|[1-7][0-9]|80)$/.test(env.SITE_DAILY_MAX||'')?Number(env.SITE_DAILY_MAX):80;
async function identity(req){
 const id=req.headers.get('oai-authenticated-user-id'),email=req.headers.get('oai-authenticated-user-email');
 if(!id||!email)return null;
 const hash=await crypto.subtle.digest('SHA-256',new TextEncoder().encode('hl/account/v1/'+id));
 return Array.from(new Uint8Array(hash),b=>b.toString(16).padStart(2,'0')).join('');
}
// Every query, including the context setup and cleanup, runs inside a single D1 batch.
// A failed statement rolls back scope creation. No scope means no visible rows.
async function scoped(env,actor,...queries){
 if(!actor||!env.DB)throw Error('unavailable');
 const bind=([sql,...args])=>args.length?env.DB.prepare(sql).bind(...args):env.DB.prepare(sql);
 const result=await env.DB.batch([
  bind(['INSERT INTO account_scope(singleton,principal) VALUES(1,?)',actor]),
  ...queries.map(bind),bind(['DELETE FROM account_scope WHERE singleton=1 AND principal=?',actor])
 ]);
 return result.slice(1,-1);
}
function sameSite(req){
 return req.headers.get('origin')===new URL(req.url).origin&&req.headers.get('x-hl-action')==='1';
}
async function readSmall(req,cap){
 if(!req.body||Number(req.headers.get('content-length'))>cap)return null;
 const bytes=new Uint8Array(cap),reader=req.body.getReader();let n=0;
 for(;;){
  const {done,value}=await reader.read();if(done)break;
  if(n+value.length>cap){await reader.cancel();return null}
  bytes.set(value,n);n+=value.length;
 }
 return new TextDecoder('utf-8',{fatal:true}).decode(bytes.subarray(0,n));
}
async function account(req,env,path){
 const actor=await identity(req);
 if(path==='/api/account'&&req.method==='GET'&&!actor)return json({authenticated:false,enabled:false});
 if(!actor)return error(401,'login');
 const stamp=actor.slice(0,32);
 if(path==='/api/account'&&req.method==='GET'){
  const day=dayAt(Date.now());
  const [settings,used,vault,calls,windowCalls]=await scoped(env,actor,
   ['SELECT daily FROM my_limits'],
   ['SELECT COUNT(*) AS n FROM my_calls WHERE day=? AND charged=1',day],
   ['SELECT revision,updated,length(ciphertext) AS bytes FROM my_vaults'],
   ['SELECT request_id,started,dimension,model,status,charged,elapsed,input_tokens,output_tokens FROM my_calls ORDER BY started DESC LIMIT 30'],
   ['SELECT started FROM my_calls WHERE charged=1 AND started>? ORDER BY started',Date.now()-60000]);
  const max=maxDaily(env),limit=Math.min(max,settings.results[0]?.daily??max),count=used.results[0].n;
  return json({authenticated:true,stamp,day,enabled:personalKeys(env),keyMode:"user",limit,max,used:count,remaining:personalKeys(env)?Math.max(0,limit-count):0,
   cooldowns:windowCalls.results.map(r=>Math.max(0,60000+r.started-Date.now())),vault:vault.results[0]??null,calls:calls.results});
 }
 // Pin a tab to its initial account, even after another tab changes sign-in.
 if(req.headers.get('x-hl-account')!==stamp)return error(409,'account_changed');
 if(path==='/api/workspace')return workspace(req,env,actor);
 if(path==='/api/vault'&&req.method==='GET'){
  const [r]=await scoped(env,actor,['SELECT ciphertext,revision FROM my_vaults']);
  return r.results[0]?json(r.results[0]):error(404,'missing');
 }
 if(!sameSite(req))return error(403,'origin');
 if(path==='/api/limit'&&req.method==='PUT'){
  const limit=await readSmall(req,2);
  if(!/^[0-8]$/.test(limit)||Number(limit)>maxDaily(env))return error(400,'invalid');
  await scoped(env,actor,['INSERT INTO lab_limits(owner,daily,updated) VALUES(?,?,?) ON CONFLICT(owner) DO UPDATE SET daily=excluded.daily,updated=excluded.updated',actor,Number(limit),Date.now()]);
  return json({ok:true});
 }
 if(path==='/api/vault'&&['PUT','DELETE'].includes(req.method)){
  const prior=req.headers.get('x-hl-revision');
  if(prior!=='new'&&!/^[a-f0-9-]{36}$/.test(prior||''))return error(428,'version');
  if(req.method==='DELETE'){
   const [r]=await scoped(env,actor,['DELETE FROM lab_vaults WHERE owner=? AND revision=?',actor,prior]);
   return r.meta.changes===1?json({ok:true}):error(409,'conflict');
  }
  const v=await readSmall(req,1398104);
  if(!v||v.length<68||v.length%4||!v.startsWith('SExBQj')||!/^[A-Za-z0-9+/]+={0,2}$/.test(v))return error(400,'invalid_backup');
  const revision=crypto.randomUUID();
  const q=prior==='new'?['INSERT INTO lab_vaults(owner,revision,ciphertext,updated) VALUES(?,?,?,?) ON CONFLICT(owner) DO NOTHING',actor,revision,v,Date.now()]:
   ['UPDATE lab_vaults SET revision=?,ciphertext=?,updated=? WHERE owner=? AND revision=?',revision,v,Date.now(),actor,prior];
  const [r]=await scoped(env,actor,q);
  return r.meta.changes===1?json({revision}):error(409,'conflict');
 }
 if(path==='/api/review'&&req.method==='POST')return review(req,env,actor);
 return error(405,'method');
}
async function reserve(env,actor,id,dimension,t){
 const day=dayAt(t),enabled=personalKeys(env);
 // Insert exactly one immutable reservation per user/request. Never send before commit.
 const gate=`CASE WHEN ?=0 THEN 'disabled'
 WHEN (SELECT count(*) FROM my_calls WHERE day=? AND charged=1)>=MIN(?,COALESCE((SELECT daily FROM my_limits),?))
 OR (SELECT count(*) FROM my_calls WHERE started>? AND charged=1)>=4
 OR COALESCE((SELECT n FROM site_daily WHERE day=?),0)>=? THEN 'quota'
 ELSE 'pending' END`;
 const sql=`INSERT INTO lab_calls(owner,request_id,day,started,dimension,model,status,charged)
 SELECT ?,?,?,?,?,?,decision,CASE WHEN decision='pending' THEN 1 ELSE 0 END FROM (SELECT ${gate} AS decision)
 WHERE decision='pending' OR (SELECT count(*) FROM my_calls WHERE day=? AND charged=0)<20
 ON CONFLICT(owner,request_id) DO NOTHING`;
 const [prior,,row]=await scoped(env,actor,
  ['SELECT 1 FROM my_calls WHERE request_id=?',id],
  [sql,actor,id,day,t,dimension,MODEL,Number(enabled),day,maxDaily(env),maxDaily(env),t-60000,day,maxSite(env),day],
  ['SELECT status FROM my_calls WHERE request_id=?',id],
  ['DELETE FROM lab_calls WHERE owner=? AND started<?',actor,t-90*86400000]);
 if(prior.results.length)return 'duplicate';
 return row.results[0]?.status??(enabled?'quota':'disabled');
}
async function settle(env,actor,id,t,status,usage){
 const count=x=>Number.isSafeInteger(x)&&x>=0?x:null;
 await scoped(env,actor,["UPDATE lab_calls SET status=?,elapsed=?,input_tokens=?,output_tokens=? WHERE owner=? AND request_id=? AND status='pending'",
  status,Math.max(0,Date.now()-t),count(usage?.prompt_tokens),count(usage?.completion_tokens),actor,id]);
}
