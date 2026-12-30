export const paperDemo=typeof location!=='undefined'&&(location.pathname==='/resnet.html'||(location.protocol==='file:'&&document.documentElement.hasAttribute('data-paper-demo')));
export const ruleModel="规则预审";
export const embeddingActive=()=>false;
export const embedTexts=async()=>[];
export const downloadModel=()=>Response.json({detail:"无需下载模型。"},{status:400});
export let session=null;
// The active credential lives only in this module. It is never part of workspace state.
let personalKey='',generation=0;
export const hasKey=()=>!!(session?.authenticated&&session.enabled&&personalKey);
export const keyGeneration=()=>generation;
export function removeKey(){
 personalKey='';generation++;
 if(typeof window!=='undefined')window.dispatchEvent(new Event('hl-key-change'));
}
export function useKey(value){
 if(!session?.authenticated||!session.enabled)throw Error('请先登录并确认个人密钥功能可用。');
 const next=value.trim();
 if(!/^sk-[A-Za-z0-9_-]{12,250}$/.test(next))throw Error('请输入以 sk- 开头的 DeepSeek 官方 API Key，不要包含空格。');
 personalKey=next;generation++;
 window.dispatchEvent(new Event('hl-key-change'));
}
if(typeof window!=='undefined')window.addEventListener('pagehide',removeKey);
export async function syncSession(){
 if(paperDemo)return {authenticated:false,enabled:false};
 const response=await fetch('/api/account',{cache:'no-store',redirect:'error'});
 if(!response.ok)throw Error('账户服务暂不可用，仍可使用规则预审。');
 const next=await response.json();
 if(session&&session.stamp!==next.stamp){
  removeKey();if(typeof window!=='undefined')window.dispatchEvent(new Event('hl-account-changed'));throw Error('登录账户已变化。请先加密保存本页项目，再刷新页面。');
 }
 if(personalKey&&!next.enabled)removeKey();
 session=next;return session;
}
export async function secured(path,method,body,extra={}){
 if(!session?.authenticated)throw Error('请先登录。');
 const response=await fetch(path,{method,body,cache:'no-store',redirect:'error',signal:AbortSignal.timeout(105000),
  headers:{'X-HL-Account':session.stamp,'X-HL-Action':'1',...extra}});
 const result=await response.json();
 if(!response.ok){
  if(['login','account_changed','invalid_key'].includes(result.code)&&personalKey)removeKey();
  if(['login','account_changed'].includes(result.code)&&typeof window!=='undefined')window.dispatchEvent(new Event('hl-account-changed'));
  const msg=({invalid_result:'模型返回的结构不符合要求，本次记为失败。',invalid_tool:'模型请求的工具或参数不在授权范围内，已停止该视角。',invalid_key:'密钥无效或已过期，已从本页移除。请重新填写 DeepSeek 官方 API Key。',balance:'DeepSeek 账户余额不足，请检查余额。',provider_denied:'DeepSeek 拒绝访问，请检查密钥权限。',provider_limit:'DeepSeek 请求过于频繁，请稍后重试。',timeout:'模型响应超时，请稍后重试。',account_changed:'账户已变化，请先保存到本地再刷新。',conflict:'云端版本已变化，请重新打开账户面板核对。',login:'登录已失效，请重新登录。',quota:'已达调用上限，请稍后重试或选择规则预审。',disabled:'站点已暂停个人密钥调用。',duplicate:'此请求已处理。',invalid:'请检查必填项，方案需在 12000 字以内。'})[result.code]||'请求未完成，请稍后重试。';
  throw Object.assign(Error(msg),{code:result.code,trace:result.trace||[],publicMessage:msg,halt:['balance','invalid_key','provider_denied','provider_limit','login','account_changed','quota','disabled'].includes(result.code)});
 }
 return result;
}
export function modelConfig(){
 const enabled=hasKey();
 return {model:ruleModel,model_ready:true,browser_models:true,local_models:{embedding:{ready:false}},
 review_models:[{name:ruleModel,label:"仅当前标签页",ready:true},{name:"DeepSeek",label:enabled?"个人 API Key":session?.authenticated?"请填写个人密钥":"登录后使用",ready:enabled}]};
}
export async function reviewWithModel(model,dimension,source,opts={}){
 if(model!=="DeepSeek"||!hasKey())throw Object.assign(Error(),{publicMessage:'请在审查方式中填写自己的 DeepSeek API Key。',halt:true});
 const plan=Object.fromEntries(source.filter(s=>s.kind==="plan").map(s=>[s.field,s.text]));
 const evidence=source.filter(x=>x.kind!=='plan'&&x.shared===true).map(({source_id,text})=>({source_id,text}));
 const data=await secured('/api/review','POST',JSON.stringify({dimension,plan,evidence,promptVersion:opts.promptVersion??"v4",useTools:opts.useTools===true,apiKey:personalKey}),{'Content-Type':'application/json','X-HL-Review':'1','X-HL-Request':crypto.randomUUID()});
 if(opts.calls)opts.calls.push(...(data.trace||[]));
 return data.findings;
}
