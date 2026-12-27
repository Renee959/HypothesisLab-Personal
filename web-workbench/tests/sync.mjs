import worker from '../dist/server/index.js';
import assert from 'node:assert/strict';
import {fixture} from './db.mjs';
const {db,DB}=fixture(),env={DB,WORKSPACE_KEY:'a'.repeat(64)};
const origin='https://test.invalid',handles={};
const request=(name,path='account',method='GET',body,headers={})=>worker.fetch(new Request(origin+'/api/'+path,{method,body,headers:{
 ...(name?{'oai-authenticated-user-id':name,'oai-authenticated-user-email':name+'@example.invalid'}:{}),
 origin,'X-HL-Account':handles[name]||'','X-HL-Action':'1',...headers
}}),env);
async function load(name){
 const r=await request(name);assert.equal(r.status,200);const u=await r.json();handles[name]=u.stamp;return u;
}

import {gzipSync} from 'node:zlib';
import {randomBytes} from 'node:crypto';
const put=(name,payload,rev='new',headers={})=>request(name,'workspace','PUT',payload,{'X-HL-Revision':rev,...headers});
const read=async name=>(await request(name,'workspace')).json();
assert.equal((await request('','workspace')).status,401);
for(const name of ['alice','bob']){
 await load(name);assert.equal((await read(name)).revision,'new');
}
const data=gzipSync(randomBytes(610000)).toString('base64');
assert.equal((await put('alice',data,'new',{origin:'https://third.invalid'})).status,403);
assert.equal((await put('bob',data,'new',{'X-HL-Account':handles.alice})).status,409);
assert.equal((await put('alice','invalid')).status,400);
const first=await put('alice',data);
assert.equal(first.status,200);
assert.equal((await put('alice',data)).status,409);
const a=await read('alice');
assert.equal(a.payload===data,true);
assert.equal((await read('bob')).payload,undefined);
assert.equal((await put('bob',data,a.revision)).status,409);
assert.equal(db.prepare('SELECT count(*) n FROM lab_chunks').get().n,2);
assert.equal(db.prepare('SELECT * FROM my_chunks').all().length,0);
assert.throws(()=>db.exec('DELETE FROM lab_workspaces'),/scope/);
assert.throws(()=>db.exec('DELETE FROM lab_chunks'),/scope/);
assert.notDeepEqual(db.prepare('SELECT payload FROM lab_chunks').get().payload.slice(0,32),new Uint8Array(Buffer.from(data,'base64').slice(0,32)));
const small=gzipSync('{"projects":[]}').toString('base64');
assert.equal((await put('alice',small,a.revision)).status,200);
assert.equal((await read('alice')).payload,small);
assert.equal(db.prepare('SELECT count(*) n FROM lab_chunks').get().n,1);
env.WORKSPACE_KEY='b'.repeat(64);
assert.equal((await request('alice','workspace')).status,503);
env.WORKSPACE_KEY='a'.repeat(64);
assert.equal((await read('alice')).payload,small);
console.log('OK workspace provisioning, cross-account isolation, stale writes, origin, two-part roundtrip, key mismatch');
