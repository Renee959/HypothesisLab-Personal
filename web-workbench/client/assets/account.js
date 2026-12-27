import {syncSession,secured,hasKey,removeKey} from './browser-models.js?v=web3';
const $=id=>document.getElementById(id);
const time=t=>new Date(t).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});
const status={success:'成功',pending:'等待结果',disabled:'未开放',quota:'超出限额',upstream:'上游异常',invalid_result:'格式异常',unavailable:'请求失败',timeout:'超时'};
export function setupAccount(reconnect){
 const dialog=$('account'),msg=$('a-message');
 let data,seq=0;
 function render(user){
  $('account-open').textContent=user.authenticated?'账户与用量':'注册 / 登录';
  $('a-guest').hidden=user.authenticated;$('a-member').hidden=!user.authenticated;
  if(!user.authenticated)return;
  $('a-id').textContent='个人账户 · '+user.stamp.slice(0,8);
  document.querySelector('.rail-note').textContent='个人工作区 · 云端同步';
  $('a-mode').textContent=user.enabled?(hasKey()?'本页已设置密钥':'需个人 API Key'):'暂不可用';
  $('a-key').textContent=hasKey()?'管理个人 API Key':'设置个人 API Key';
  $('a-count').textContent='本站今日已用 '+user.used+' 次 · 剩余上限 '+user.remaining+' 次'+(user.enabled?'（另受全站上限约束）':'');
  $('a-limit').replaceChildren(...Array.from({length:user.max+1},(_,i)=>new Option(i+' 次',String(i),false,i===user.limit)));
  $('a-backup').textContent=user.vault?'上次保存于 '+time(user.vault.updated)+'。再次上传将替换该版本。仅空工作区可以恢复。':'尚未上传。密码仅在浏览器中使用，遗失后无法找回。';
  $('a-delete').disabled=$('a-restore').disabled=!user.vault;
  $('a-log').replaceChildren();
  if(!user.calls.length)$('a-log').textContent='暂无模型调用记录。';
  for(const item of user.calls){
   const line=document.createElement('details'),title=document.createElement('summary'),desc=document.createElement('p');
   title.textContent=[time(item.started),item.dimension,status[item.status]||'未知',item.charged?'计 1 次':'不计次'].join(' · ');
   desc.textContent=item.model+' · '+(item.elapsed==null?'耗时未知':item.elapsed+' ms')+' · 输入 '+(item.input_tokens??'—')+' / 输出 '+(item.output_tokens??'—')+' Token · 编号 '+item.request_id;
   line.append(title,desc);$('a-log').append(line);
  }
 }
 async function load(message='',init=false){
  const id=++seq;
  msg.textContent='正在核对账户…';
  $('a-guest').hidden=$('a-member').hidden=true;
  try{
   const user=await syncSession();
   if(id!==seq)return;
   data=user;render(user);msg.textContent=message;
   if(init)await reconnect();
  }catch(e){msg.textContent=e.message;$('a-guest').hidden=false}
 }
 $('account-open').onclick=()=>{dialog.showModal();load()};

 $('a-key').onclick=()=>{dialog.close();dispatchEvent(new Event('hl-key-open'))};
 $('a-close').onclick=()=>dialog.close();
 $('a-update').onclick=async()=>{
  try{await secured('/api/limit','PUT',$('a-limit').value);await load('已更新个人每日上限。')}
  catch(e){msg.textContent=e.message}
 };
 $('a-refresh').onclick=()=>load();
 $('a-delete').onclick=async()=>{
  if(!data.vault||!confirm('删除云端加密备份后无法恢复。当前标签页和本地文件将保留。确定删除？'))return;
  try{await secured('/api/vault','DELETE',undefined,{'X-HL-Revision':data.vault.revision});await load('已删除云端备份。')}
  catch(e){msg.textContent=e.message}
 };
 for(const op of ['save','restore'])$('a-'+op).onclick=()=>{
  dialog.close();dispatchEvent(new CustomEvent('vault-request',{detail:{restore:op==='restore',revision:data.vault?.revision??'new'}}));
 };
 addEventListener('vault-saved',()=>{dialog.showModal();load('加密工作区已保存。')});
 load('',true);
}
