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
