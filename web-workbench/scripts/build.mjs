import fs from 'node:fs';
const files={};
for(const name of ['index.html','assets/paper-workspace.js','assets/resnet.js','assets/arbitration.js','assets/app.js','assets/sync.js','assets/evaluation.js','assets/eval-panel.js','assets/study-data.js','assets/probe-summary.js','assets/style.css','assets/browser-documents.js','assets/browser-models.js','assets/browser-review.js','assets/browser-workspace.js','assets/vault.js','assets/account.js','assets/evidence.js','assets/planner.js','assets/trace-panel.js','assets/evidence-panel.js','assets/fflate.js','assets/fflate.LICENSE','assets/pdf.js','assets/pdf.worker.js','assets/pdf.LICENSE']){
 files['/'+name]=fs.readFileSync('client/'+name,'utf8');
}
// The public demo and personal workspace share the same HTML shell.
files['/resnet.html']=files['/index.html'];
fs.mkdirSync('dist/server',{recursive:true});
fs.mkdirSync('dist/.openai',{recursive:true});
fs.copyFileSync('.openai/hosting.json','dist/.openai/hosting.json');
if(JSON.parse(fs.readFileSync('.openai/hosting.json','utf8')).d1){
 fs.cpSync('drizzle','dist/drizzle',{recursive:true});
}else{
 for(const file of ['0000_quota.sql','meta/_journal.json'])fs.rmSync('dist/drizzle/'+file,{force:true});
}
fs.writeFileSync('dist/server/index.js','const FILES='+JSON.stringify(files)+';\n'+fs.readFileSync('worker/workspace.js','utf8')+'\n'+fs.readFileSync('worker/accounts.js','utf8')+'\n'+fs.readFileSync('worker/index.js','utf8'));
