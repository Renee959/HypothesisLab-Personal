// Only authenticated Sites identities reach this handler. Clients never receive the key.
const maxWorkspace = 6 * 1024 * 1024, partSize = 512 * 1024;
async function workspaceCipher(env,actor,revision,bytes,encrypt) {
 const enc=new TextEncoder();
 const root=await crypto.subtle.importKey('raw',enc.encode(env.WORKSPACE_KEY),'HKDF',false,['deriveKey']);
 const key=await crypto.subtle.deriveKey({name:'HKDF',hash:'SHA-256',salt:enc.encode(actor),info:enc.encode('hl/sync/1')},root,{name:'AES-GCM',length:256},false,['encrypt','decrypt']);
 const iv=encrypt?crypto.getRandomValues(new Uint8Array(12)):bytes.slice(0,12);
 const options={name:'AES-GCM',iv,additionalData:enc.encode(actor+'/'+revision)};
 if(!encrypt)return new Uint8Array(await crypto.subtle.decrypt(options,key,bytes.subarray(12)));
 const ciphertext=new Uint8Array(await crypto.subtle.encrypt(options,key,bytes));
 const result=new Uint8Array(ciphertext.length+12);
 result.set(iv);result.set(ciphertext,12);
 return result;
}
function base64Of(bytes){
 let s='';
 for(let i=0;i<bytes.length;i+=16384)s+=String.fromCharCode(...bytes.subarray(i,i+16384));
 return btoa(s);
}
async function workspace(req,env,actor) {
 if(!/^[0-9a-f]{64}$/.test(env.WORKSPACE_KEY||''))return error(503,'offline');
 if(req.method==='GET'){
  const [,meta,parts]=await scoped(env,actor,
   ["INSERT INTO lab_workspaces(owner,created,revision) VALUES(?,?,'new') ON CONFLICT(owner) DO NOTHING",actor,Date.now()],
   ['SELECT created,updated,revision FROM my_workspaces'],
   ['SELECT payload FROM my_chunks WHERE revision=(SELECT revision FROM my_workspaces) ORDER BY part']);
  const row=meta.results[0];
  if(row.revision==='new')return json(row);
  const buffers=parts.results.map(p=>new Uint8Array(p.payload));
  const bytes=new Uint8Array(buffers.reduce((n,p)=>n+p.length,0));
  let offset=0;
  for(const part of buffers){bytes.set(part,offset);offset+=part.length}
  return json({...row,payload:base64Of(await workspaceCipher(env,actor,row.revision,bytes,false))});
 }
 if(req.method!=='PUT')return error(405,'method');
 if(!sameSite(req))return error(403,'origin');
 const prior=req.headers.get('x-hl-revision');
 if(prior!=='new'&&!/^[a-f0-9-]{36}$/.test(prior||''))return error(428,'version');
 const data=await readSmall(req,Math.ceil(maxWorkspace/3)*4);
 if(!data)return error(413,'too_large');
 if(!data.startsWith('H4sI')||data.length%4||!/^[A-Za-z0-9+/]+={0,2}$/.test(data))return error(400,'invalid');
 const revision=crypto.randomUUID(),updated=Date.now();
 const bytes=await workspaceCipher(env,actor,revision,Uint8Array.from(atob(data),c=>c.charCodeAt(0)),true);
 // Concurrent writers cannot replace the chunks if their optimistic update missed.
 const queries=[['UPDATE lab_workspaces SET revision=?,updated=? WHERE owner=? AND revision=?',revision,updated,actor,prior],
  ['DELETE FROM lab_chunks WHERE owner=? AND EXISTS(SELECT 1 FROM my_workspaces WHERE revision=?)',actor,revision]];
 for(let i=0;i<bytes.length;i+=partSize)queries.push([
  'INSERT INTO lab_chunks(owner,revision,part,payload) SELECT owner,revision,?,? FROM my_workspaces WHERE revision=?',
  i/partSize,bytes.slice(i,i+partSize),revision]);
 const [result]=await scoped(env,actor,...queries);
 return result.meta.changes===1?json({revision,updated}):error(409,'conflict');
}
