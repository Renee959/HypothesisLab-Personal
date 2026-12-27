import {unsaved,managed} from './sync.js';
import {snapshot,restore,saveDraft} from './browser-workspace.js?v=web3';
import {secured,hasKey} from './browser-models.js?v=web3';
import {ruleModel} from './browser-models.js?v=web3';
const store=new Map();
const draft=k=>k?.startsWith('hl-draft:');
export const tabStore={
 getItem:k=>draft(k)?snapshot().drafts.find(x=>x.key===k)?.value??null:store.get(k)??null,
 setItem:(k,v)=>draft(k)?saveDraft(k,v):store.set(k,v),
 removeItem:k=>draft(k)?saveDraft(k,null):store.delete(k)
};
const $=id=>document.getElementById(id);
const enc=new TextEncoder();
const magic=enc.encode('HLAB1');
const random=n=>crypto.getRandomValues(new Uint8Array(n));
async function key(password,salt){
 const base=await crypto.subtle.importKey('raw',enc.encode(password),'PBKDF2',false,['deriveKey']);
 return crypto.subtle.deriveKey({name:'PBKDF2',hash:'SHA-256',iterations:600000,salt},base,{name:'AES-GCM',length:256},false,['encrypt','decrypt']);
}
export function agree(model,plan,retry=false,allowed=[],budget={min:4,max:4}){
 if(model===ruleModel)return true;
 if(model!=='DeepSeek'||!plan)return false;
 if(!hasKey()){alert('请先设置个人 DeepSeek API Key。');dispatchEvent(new Event('hl-key-open'));return false}
 const body=Object.values(plan).join('');
 if(body.length>12000){alert('请先将方案精简至 12000 字以内。');return false}
 const evidence=allowed.length?'另含 '+allowed.length+' 项选中的依据（按视角发送）。'+(retry?'\n'+allowed.map(x=>x.text).join('\n'):''):'不附加资料片段或计算结果。';
 if(!budget.max)return confirm('本轮沿用父版本审查结果，不调用模型。确认继续？');
 const cost=budget.min===budget.max?budget.max:budget.min+'–'+budget.max;
 return confirm('使用个人 DeepSeek API Key '+(retry?'重试此项':'执行审查')+'（预计 '+cost+' 次模型调用）'+'？\n\n当前版本已填写的方案字段（约 '+body.length+' 字，含从文档填入的文字）和个人密钥将通过本站后端发送至 DeepSeek 官方接口，费用由你的 DeepSeek 账户承担。\n'+evidence+'\n不会附加整个文件、其他项目或反馈。\n\n请先移除敏感信息。若无法向第三方提供方案，请取消并选择规则预审。');
}
export function setupVault(reconnect){
 let leaving=false,opening=false,remote=false,revision='new';
 addEventListener('beforeunload',e=>{if(!leaving&&unsaved()){e.preventDefault();e.returnValue=true}});
 addEventListener('pagehide',e=>{if(e.persisted)document.documentElement.hidden=true});
 addEventListener('pageshow',e=>{if(e.persisted){leaving=true;location.reload()}});
 $('leave').onclick=()=>{
  if(managed())return;
  if(!confirm('将清空本标签页全部项目、附件与审查记录。未备份的内容无法恢复，确定继续？'))return;
  leaving=true;document.documentElement.hidden=true;
  document.querySelectorAll('input,textarea').forEach(el=>el.value='');
  location.replace(location.pathname);
 };
 const dialog=$('vault');
 function reset(){
  for(const id of ['v-pass','v-repeat','v-file'])$(id).value='';
  $('v-error').textContent='';
 }
 dialog.onclose=reset;
 $('v-close').onclick=()=>dialog.close();
 function open(mode,cloud=false,rev='new'){
  remote=cloud;revision=rev;
  if(mode&&snapshot().projects.length){alert('已有项目，不能覆盖。请在未登录的独立浏览器窗口中查看备份。');return}
  if(!mode&&!snapshot().projects.length&&!snapshot().evaluations.length){alert('请先创建项目或运行评测。');return}
  reset();opening=mode;
  $('v-file').hidden=remote||!mode;$('v-again').hidden=mode;
  $('v-title').textContent=mode?'打开加密备份':'加密保存工作区';
  $('v-submit').textContent=mode?'解密并打开':'下载备份';
  $('v-hint').textContent=mode?'只打开自己保存的 .hlab 文件。密码仅用于本页解密。登录后恢复的内容会自动同步。':'备份本标签页所有已保存的项目、方案版本、解析资料、审查记录和反馈。请先保存表单，保管好密码，遗失无法找回。';
  if(remote){
   $('v-title').textContent=mode?'恢复云端工作区':'保存到个人云端';
   $('v-submit').textContent=mode?'解密并恢复':rev==='new'?'加密并上传':'加密并替换云端版本';
   $('v-hint').textContent=mode?'仅在本页使用密码解密，恢复后自动同步到当前账户。':'云端只保留一份加密快照（最多 1 MiB），包含本页所有已保存项目及资料解析结果。密码无法找回。请先保存表单。';
  }
  dialog.showModal();
 }
 window.addEventListener('vault-request',e=>open(e.detail.restore,true,e.detail.revision));
 $('backup').onclick=()=>open(false);
 $('restore').onclick=()=>open(true);
 $('v-submit').onclick=async()=>{
  const pass=$('v-pass').value;
  if(pass.trim().length<12||(!opening&&pass!==$('v-repeat').value)){
   $('v-error').textContent='请使用至少 12 个字符，并检查两次输入是否相同。';return;
  }
  $('v-submit').disabled=true;$('v-close').disabled=true;
  dialog.oncancel=e=>e.preventDefault();
  try{
   if(opening){
    let file=$('v-file').files[0];
    if(remote){
     const data=await secured('/api/vault','GET');
     if(data.revision!==revision)throw Object.assign(Error(),{publicMessage:'云端备份已变更，请重新打开账户面板。'});
     file=new Blob([Uint8Array.from(atob(data.ciphertext),v=>v.charCodeAt(0))]);
    }
    if(!file||file.size>64*1024*1024||file.size<50)throw Error();
    const blob=new Uint8Array(await file.arrayBuffer());
    if(!magic.every((b,i)=>blob[i]===b))throw Error();
    const plain=await crypto.subtle.decrypt({name:'AES-GCM',iv:blob.slice(21,33),additionalData:magic},await key(pass,blob.slice(5,21)),blob.slice(33));
    const data=JSON.parse(new TextDecoder().decode(plain),(k,v)=>{
     if(['__proto__','prototype','constructor'].includes(k))throw Error();
     if(['id','version_id','project_id','parent_id','document_id','run_id','source_run'].includes(k)&&v!=null&&(!/^[\da-f-]{36}$/i.test(v)))throw Error();
     if(['number','attempts'].includes(k)&&!Number.isSafeInteger(v))throw Error();
     return v;
    });
    restore(data);
    await reconnect();
   }else{
    const salt=random(16),iv=random(12);
    const payload=enc.encode(JSON.stringify(snapshot()));
    if(payload.length>64*1024*1024-49){$('v-error').textContent='本次备份超过 64 MiB 上限。';return}
    const cipher=await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:magic},await key(pass,salt),payload);
    if(remote){
     const bytes=new Uint8Array(await new Blob([magic,salt,iv,cipher]).arrayBuffer());
     if(bytes.length>1048576){$('v-error').textContent='超过 1 MiB，请改用本地加密保存。';return}
     let raw='';
     for(let i=0;i<bytes.length;i+=16384)raw+=String.fromCharCode(...bytes.subarray(i,i+16384));
     await secured('/api/vault','PUT',btoa(raw),{'X-HL-Revision':revision});
     dialog.close();window.dispatchEvent(new Event('vault-saved'));return;
    }
    const a=document.createElement('a');
    a.href=URL.createObjectURL(new Blob([magic,salt,iv,cipher],{type:'application/octet-stream'}));
    a.download='HypothesisLab-'+Date.now()+'.hlab';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000);
   }
   dialog.close();
  }catch(e){$('v-error').textContent=e.publicMessage||(opening?'无法打开，请核对备份文件、大小和密码。':'未能保存，请保持标签页打开并重试。')}
  finally{$('v-submit').disabled=false;$('v-close').disabled=false;dialog.oncancel=null}
 };
}
