import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {readFileSync,writeFileSync,mkdtempSync,rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {pathToFileURL} from "node:url";
import {patchModelOwnerList} from "./patch-model-owner-list-identity.mjs";
// Usage: node patch-model-owner-list-identity.test.mjs /path/to/exact-deployed-model-terms-route.mjs
const source=readFileSync(process.argv[2],"utf8");
assert.throws(()=>patchModelOwnerList(source+"\n"),/version changed/);
const dir=mkdtempSync(join(tmpdir(),"bob-list-selection-test-"));
try{
writeFileSync(join(dir,"research-input.mjs"),"import {createHash} from \"node:crypto\";\nexport async function memberIds(row,n){\n if(!row||createHash(\"sha256\").update(row.payload).digest(\"hex\")!==row.digest)return [];\n const p=JSON.parse(row.payload);\n if(p.realOrders!==false||p.tradeApproved!==false||p.scope!==\"unverified-app-observations-not-market-inputs\"||Date.parse(p.receivedAt)>n||n-Date.parse(p.originalList.uploadedAt)>14*3600000)return [];\n return p.isins.filter(id=>p.results.some(v=>v.isin===id&&v.matchedCurrentList===true));\n}\nexport const observeMembers=async()=>({items:[]});\nexport const auditItems=async()=>[];\nexport const staticAudit=()=>false;\n");
writeFileSync(join(dir,"patched.mjs"),patchModelOwnerList(source));
const {selectModelOwnerList,modelTermsResponse}=await import(pathToFileURL(join(dir,"patched.mjs")));
const now=Date.parse("2026-12-15T09:00:00Z"),today=Date.parse("2026-12-14T16:30:00Z");
const mk=(isins,n,{batch="A",matched=isins,age=0,upload=n-3600000,rev=1}={})=>{
 const p={scope:"unverified-app-observations-not-market-inputs",tradeApproved:false,realOrders:false,originalList:{batchId:batch,uploadedAt:new Date(upload).toISOString()},receivedAt:new Date(n-age).toISOString(),isins,results:matched.map(isin=>({isin,matchedCurrentList:true})),revision:rev};
 const payload=JSON.stringify(p);return {payload,digest:createHash("sha256").update(payload).digest("hex")};
};
function fixture(rows){let scans=0;const owner={rows,prepare(sql){return {first:async()=>owner.rows[0],all:async()=>{scans++;return {results:owner.rows.slice(0,24)}}}},get scans(){return scans}};return owner;}
let broad=mk(["L1","L2","S1"],now,{age:120000,rev:1}),target=mk(["L1"],now,{rev:2});
let d=fixture([target,broad]);let a=await selectModelOwnerList(d,now);assert.equal(a.row.digest,broad.digest);assert.equal(a.list.ids.length,3);assert.equal(d.scans,1);
let a2=await selectModelOwnerList(d,now+60000);assert.equal(a2.list.key,a.list.key);assert.equal(d.scans,1);
const newer=mk(["S1"],now,{rev:3});d.rows=[newer,target,broad];assert.equal((await selectModelOwnerList(d,now)).row.digest,broad.digest);
let n=mk(["L1"],now,{batch:"B",rev:4});d.rows=[n,broad];assert.equal((await selectModelOwnerList(d,now)).row.digest,n.digest);
let old=mk(["L1","L2","S1"],today,{age:120000}),single=mk(["L1"],today);assert.equal((await selectModelOwnerList(fixture([single,old]),today)).row.digest,single.digest);
let t2=mk(["L1"],now,{batch:"C",rev:6}),partial=mk(["L1","L2","S1"],now,{batch:"C",matched:["L1","L2"],age:120000});assert.equal((await selectModelOwnerList(fixture([t2,partial]),now)).row.digest,t2.digest);
let t3=mk(["L1"],now,{batch:"D",rev:7}),c1=mk(["L1","L2"],now,{batch:"D",age:120000}),c2=mk(["L1","S1"],now,{batch:"D",age:180000});assert.equal((await selectModelOwnerList(fixture([t3,c1,c2]),now)).row.digest,t3.digest);
let invalid=mk(["L1","L2","S1"],now,{batch:"E",age:120000}),t4=mk(["L1"],now,{batch:"E",rev:8});invalid.digest="0".repeat(64);assert.equal((await selectModelOwnerList(fixture([t4,invalid]),now)).row.digest,t4.digest);
const t5=mk(["L1"],now,{batch:"F",rev:9}),b5=mk(["L1","L2","S1"],now,{batch:"F",age:120000});d=fixture([t5,b5]);const head=await modelTermsResponse(d,null,false,now);assert.equal(head.members.length,3);
const savedNow=Date.now;Date.now=()=>now;try{
const next=await modelTermsResponse(d,null,true,now,async row=>{assert.equal(row.digest,b5.digest);return {items:[]}});assert.equal(next.status,"no-eligible-terms");
const abort=await modelTermsResponse(d,null,true,now,async()=>{d.rows=[mk(["L1"],now,{batch:"G",rev:10}),b5];return {items:[]}});assert.equal(abort.status,"list-changed");
}finally{Date.now=savedNow}
console.log("10 targeted assertions passed; no live writes, no provider calls.");

}finally{rmSync(dir,{recursive:true,force:true})}
