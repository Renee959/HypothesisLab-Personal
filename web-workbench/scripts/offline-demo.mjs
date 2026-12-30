// Bundle the same workbench shell and browser modules. No remote imports.
import fs from 'node:fs';
const read=p=>fs.readFileSync('client/'+p,'utf8');
const uri=js=>'data:text/javascript;base64,'+Buffer.from(js).toString('base64');
const modules={};
const online='https://hypothesislab-ruimin.sprysouffle9.chatgpt.site/';
function include(name){
 if(Object.hasOwn(modules,name))return;
 modules[name]=null;
 let source=read('assets/'+name);
 if(!['fflate.js','pdf.js'].includes(name)){
  source=source.replace(/((?:from\s*|import\()\s*['"])\.\/([\w.-]+\.js)(?:\?v=web3)?(['"])/g,(_,before,child,end)=>{
   include(child);
   return before+child+end;
  });
 }
 if(name==='browser-documents.js'){
  source=source.replace('new URL("./pdf.worker.js",import.meta.url).href',()=>JSON.stringify(uri(read('assets/pdf.worker.js'))));
 }
 if(name==='app.js')source=source.replaceAll('href="/"','href="'+online+'"');
 modules[name]=uri(source);
}
include('app.js');
const html=read('index.html').replace('<html lang="zh-CN">','<html lang="zh-CN" data-paper-demo>')
 .replace(/<link rel="stylesheet"[^>]+>/,()=>'<style>'+read('assets/style.css')+'</style>')
 .replace(/<script type="module" src="[^"]+"><\/script>/,()=>
  '<script type="importmap">'+JSON.stringify({imports:modules})+'</script><script type="module">import "app.js";</script>');
fs.mkdirSync('dist',{recursive:true});
fs.writeFileSync('dist/HypothesisLab-ResNet.html',html);
