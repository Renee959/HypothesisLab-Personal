import assert from 'node:assert/strict';
import {parseTable,prepare,checkOverlap,documentSearch,calculateMetrics} from '../client/assets/evidence.js';
import {issuesFor,reportText} from '../client/assets/browser-review.js';
import worker from '../dist/server/index.js';
import {fixture} from './db.mjs';
const train={kind:'csv',name:'train.csv',id:'a',table:parseTable('id,x\r\n001,"a,b"\r\n002,"two\nlines"\r\n002,"""quoted"""\r\n,empty',',')};
const test={kind:'tsv',name:'test.tsv',id:'b',table:parseTable('id\ttruth\tpred\n002\tA\tA\n7\tB\tA\n8\tB\tB\n\tB\t','\t')};
assert.equal(train.table.rows[2][1],'"quoted"');
assert.equal(train.table.rows[0][0],'001');
assert.throws(()=>parseTable('a,a\n1,2',','));
assert.throws(()=>parseTable('a,b\n"unclosed,b',','));
assert.throws(()=>parseTable('a,b\n1',','));
assert.throws(()=>checkOverlap(test,test,'id'));
assert.throws(()=>calculateMetrics(test,'truth','truth'));
const plan={question:'研究文本识别',metrics:'Macro-F1',dataset:'公开样本',hypothesis:'不同词表会改变识别效果',comparison:'基线和新词表',task_type:'分类'};
const paper={id:'c',kind:'pdf',name:'paper.pdf',chunks:[{id:'p1',locator:'第 9 页',text:'在测试集上报告 Macro-F1 与准确率，逐类别评估。'}]};
const docs=[train,test,paper];
const cfg={target:'b',train:'a',key:'id',actual:'truth',predicted:'pred'};
const materials=prepare(plan,docs,cfg);
const pick=k=>materials.find(x=>x.source_id==='tool:'+k);
assert.match(pick('profile').text,/空白单元格 2 个/);
assert.match(pick('overlap').text,/1\/3.*33.33%/);
assert.match(pick('overlap').detail,/测试 1 ↔ 训练 2/);
assert.match(pick('metrics').text,/2\/3.*0.6667/);
assert.equal(documentSearch(plan,[test,train]).length,0);
assert.equal(documentSearch(plan,[{...paper,chunks:[{text:'晴天 风筝'}]}]).length,0);
assert(documentSearch(plan,[paper])[0].roles.includes('metrics'));
assert.equal(prepare(plan,[test],cfg).length,2);
const run={materials,steps:[],decisions:{},version:{number:1,content:plan}};
assert.equal(issuesFor(run)[0].field,'split');
assert.match(reportText(run,[],[]),/重叠率 33.33%/);
const {db,DB}=fixture();
const req=(path,body)=>worker.fetch(new Request('https://test.invalid/api/'+path,{method:body?'POST':'GET',headers:{
 'oai-authenticated-user-id':'test','oai-authenticated-user-email':'test@example.invalid','origin':'https://test.invalid',
 'x-hl-action':'1','x-hl-review':'1','content-type':'application/json','x-hl-request':crypto.randomUUID(),'x-hl-account':body?stamp:''
},body:body?JSON.stringify(body):undefined}),{DB});
const {stamp}=await (await req('account')).json();
const packet={dimension:'评价指标',plan,apiKey:'sk-synthetic-test-key',evidence:[{source_id:'doc:0',text:'测量 Macro-F1 指标。'},{source_id:'tool:metrics',text:pick('metrics').text}]};
let called=0;
globalThis.fetch=async(url,opt)=>{
 called++;
 assert.deepEqual(JSON.parse(JSON.parse(opt.body).messages[1].content),{plan,evidence:packet.evidence});
 const findings=[{field:'metrics',title:'检查口径',evidence:[{source_id:'doc:0',quote:'测量 Macro-F1'},{source_id:'doc:0',quote:'伪造引文'},{source_id:'tool:metrics',quote:'0.6667'}]},
 {field:'metrics',title:'错误出处',evidence:[{source_id:'doc:9',quote:'测量 Macro-F1'}]}];
 return Response.json({choices:[{message:{content:JSON.stringify({findings})}}]});
};
assert.equal((await req('review',{...packet,evidence:[{source_id:'doc:0',text:'x'.repeat(481)}]})).status,400);
assert.equal((await req('review',{...packet,evidence:[packet.evidence[0],packet.evidence[0]]})).status,400);
const output=await (await req('review',packet)).json();
assert.equal(called,1);assert.equal(output.findings[0].evidence.length,2);
assert.equal(output.findings[1].judgment,'insufficient');
assert.equal(output.findings[1].evidence.length,0);
assert(!JSON.stringify(db.prepare('SELECT * FROM lab_calls').all()).includes('Macro-F1'));
console.log('OK retrieval, table schema and parsing, overlap denominator, classification metrics, report, citation validation, privacy');

import {librarySearch as searchStudy} from '../client/assets/evidence.js';
const docsForSearch=['无关内容','训练前的预处理器','训练前的预处理器'].map((text,id)=>({id,name:'研究记录',text}));
const matching=searchStudy('preprocessing',docsForSearch,3);
assert.equal(matching.length,1);
assert.ok(matching[0].semantic>0&&matching[0].rerank>0&&matching[0].id===1);
console.log('OK bilingual concept retrieval and duplicate collapse');
