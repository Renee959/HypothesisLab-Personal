import {DatabaseSync} from 'node:sqlite';
import fs from 'node:fs';
export function fixture(){
 const db=new DatabaseSync(':memory:');
 for(const entry of JSON.parse(fs.readFileSync('drizzle/meta/_journal.json')).entries)
  db.exec(fs.readFileSync('drizzle/'+entry.tag+'.sql','utf8'));
 const DB={
  prepare(sql){return {sql,args:[],bind(...args){return {sql,args}}}},
  async batch(entries){
   db.exec('BEGIN');
   try{
    const results=entries.map(({sql,args})=>{
     const s=db.prepare(sql);
     if(s.columns().length)return {results:s.all(...args),meta:{}};
     return {meta:s.run(...args),results:[]};
    });
    db.exec('COMMIT');return results;
   }catch(e){db.exec('ROLLBACK');throw e}
  }
 };
 return {db,DB};
}
