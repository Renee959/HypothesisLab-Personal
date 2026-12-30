import assert from 'node:assert/strict';
import {compare,review,report} from '../client/assets/resnet.js';
const {sources,issues}=review();
assert.equal(sources.length,3);
assert.equal(issues.length,1);
assert.equal(issues[0].proposals.length,2);
assert.equal(issues[0].conflict,true);
assert.equal(issues[0].primary,'method');
for(const [key,gap] of [['mixed','2.91'],['34','3.51'],['18','0.06']]){
 const c=compare(key);
 assert.equal(c.gap,gap);
 assert.equal(c.confounded,key==='mixed');
 assert.ok(report(key).includes(c.conclusion));
 assert.ok(report(key).includes('1512.03385'));
}
assert.throws(()=>compare('unknown'));
console.log('OK ResNet contrasts, retrieval, arbitration, export');

import {seedPaper,observation} from '../client/assets/paper-workspace.js';
import {browserFetch,snapshot} from '../client/assets/browser-workspace.js?v=web3';
import worker from '../dist/server/index.js';
const shell=async p=>(await worker.fetch(new Request('https://test.invalid'+p),{})).text();
assert.equal(await shell('/resnet.html'),await shell('/'));
assert.equal(snapshot().projects.length,0);
seedPaper(snapshot());
assert.throws(()=>seedPaper(snapshot()));
const run=await (await browserFetch('/runs/paper-review')).json();
assert.equal(run.issues.length,1);
assert.equal(run.issues[0].proposals.length,2);
assert.equal(run.issues[0].conflict,true);
assert.equal(run.steps.length,4);
assert.ok(observation('34').note.includes('3.51'));
const md=await (await browserFetch('/runs/paper-review/report')).text();
assert.ok(md.includes('2.91')&&md.includes('预设审查')&&md.includes('1512.03385'));
console.log('OK shared workbench shell, isolated paper snapshot, citations and report');
