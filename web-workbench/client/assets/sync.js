import {snapshot,restore} from './browser-workspace.js?v=web3';
import {session,secured,syncSession,removeKey} from './browser-models.js?v=web3';

let revision=null,dirty=false,busy,timer,blocked=false,delay=1000;
const $=id=>document.getElementById(id);
export const managed=()=>revision!==null;
export const unsaved=()=>managed()?!!(dirty||busy):!!(snapshot().projects.length||snapshot().evaluations.length);
function status(message,retry=false){
 $('sync-state').textContent=message;$('sync-retry').hidden=!retry;
 $('sync-state').dataset.warning=retry?'yes':'no';
}
async function encode(){
 const blob=new Blob([JSON.stringify(snapshot())]);
 if(blob.size>64*1024*1024-49)throw {code:'too_large'};
 const compressed=await new Response(blob.stream().pipeThrough(new CompressionStream('gzip'))).arrayBuffer();
 if(compressed.byteLength>6*1024*1024)throw {code:'too_large'};
 const bytes=new Uint8Array(compressed);let raw='';
 for(let i=0;i<bytes.length;i+=16384)raw+=String.fromCharCode(...bytes.subarray(i,i+16384));
 return btoa(raw);
}
async function decode(payload){
 const compressed=Uint8Array.from(atob(payload),c=>c.charCodeAt(0));
 const reader=new Blob([compressed]).stream().pipeThrough(new DecompressionStream('gzip')).getReader();
 const parts=[];let size=0;
 for(;;){
  const {value,done}=await reader.read();if(done)break;
  if((size+=value.length)>64*1024*1024){await reader.cancel();throw Error()}
  parts.push(value);
 }
 return JSON.parse(await new Blob(parts).text(),(k,v)=>{
  if(['__proto__','prototype','constructor'].includes(k))throw Error();
  if(['id','version_id','project_id','parent_id','document_id','run_id','source_run'].includes(k)&&v!=null&&!/^[\da-f-]{36}$/i.test(v))throw Error();
  if(['number','attempts'].includes(k)&&!Number.isSafeInteger(v))throw Error();
  return v;
 });
}
const saved=t=>status(t?'已自动保存 · '+new Date(t).toLocaleTimeString('zh-CN',{hour12:false}):'个人工作区 · 自动保存已开启');
function schedule(ms){clearTimeout(timer);timer=setTimeout(flush,ms)}
export async function flush(){
 if(busy)return busy;
 if(!managed()||blocked)return false;
 busy=(async()=>{
  while(dirty){
   dirty=false;
   try{
    status('正在同步…');
    const result=await secured('/api/workspace','PUT',await encode(),{'X-HL-Revision':revision});
    revision=result.revision;delay=1000;
    if(!dirty)saved(result.updated);
   }catch(e){
    dirty=true;
    if(['conflict','login','account_changed'].includes(e.code)){
     blocked=true;status((e.code==='conflict'?'另一页面已更新。':'登录状态变化。')+'已暂停同步，请下载备份后刷新。');
    }else if(e.code==='too_large'){
     status('未同步，压缩后超过 6 MiB。请下载备份。',true);
    }else{
     status('未同步，正在重试。请保留此页。',true);
     schedule(delay);delay=Math.min(delay*2,60000);
    }
    return false;
   }
  }
  return true;
 })();
 try{return await busy}finally{busy=null}
}
export async function initialize(){
 $('sync-retry').onclick=()=>location.reload();
 try{
  const user=await syncSession();
  if(!user.authenticated){status('访客数据仅存本页。注册或登录后自动保存新内容。');return true}
  const row=await secured('/api/workspace','GET');
  if(row.revision!=='new')restore(await decode(row.payload),true);
  revision=row.revision;
  $('leave').hidden=true;$('sync-retry').onclick=flush;
  $('registered').textContent='首次登录于 '+new Date(row.created).toLocaleDateString('zh-CN');
  saved(row.updated);
  addEventListener('hl-dirty',()=>{
   dirty=true;if(blocked)return;
   status('正在同步…');schedule(350);
  });
  addEventListener('online',flush);
  document.addEventListener('visibilitychange',async()=>{
   if(document.hidden){if(dirty)await flush();return}
   try{await syncSession()}catch{}
  });
  $('a-out').onclick=async e=>{
   e.preventDefault();
   if(await flush()||confirm('有改动未同步，退出将丢失这些改动。仍要退出？')){
    removeKey();document.documentElement.hidden=true;location.assign($('a-out').href);
   }
  };
  return true;
 }catch{
  status('工作区读取失败，已暂停编辑以保护云端记录。',true);
  if(session?.authenticated){
   const link=document.createElement('a');
   link.href=$('a-out').href;link.target='_top';link.textContent='退出登录';$('sync-state').append(' ',link);
  }
  return false;
 }
}
