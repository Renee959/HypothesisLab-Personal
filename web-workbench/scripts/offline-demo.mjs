// Produce a single portable HTML demo with the same browser logic and no account code.
import fs from 'node:fs';
const read=p=>fs.readFileSync('client/'+p,'utf8');
const bundle=(name,exports)=>{
 const js=read('assets/'+name+'.js').replace(/^import .*;[\r\n]+/gm,'').replace(/^export /gm,'');
 return exports?'const {'+exports+'}=(()=>{\n'+js+'\nreturn {'+exports+'};\n})();':js;
};
const source=[bundle('evidence','documentSearch'),bundle('arbitration','arbitrate'),
 bundle('resnet','rows,review,compare,draft,claim,pct,report'),bundle('resnet-view')].join('\n');
const output=read('resnet.html')
 .replace('<link rel="stylesheet" href="/assets/resnet.css">',()=>'<style>'+read('assets/resnet.css')+'</style>')
 .replace('<script type="module" src="/assets/resnet-view.js"></script>',()=>'<script type="module">'+source.replaceAll('</script>','<\\/script>')+'</script>')
 .replaceAll('href="/"','href="https://hypothesislab-ruimin.sprysouffle9.chatgpt.site/"')
 .replace('返回工作台','在线工作台');
fs.mkdirSync('dist',{recursive:true});
fs.writeFileSync('dist/HypothesisLab-ResNet.html',output);
