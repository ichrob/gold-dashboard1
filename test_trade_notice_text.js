'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const html=fs.readFileSync('Bob.html','utf8');
const fragment=(start,end)=>html.slice(html.indexOf(start),html.indexOf(end));
class Node {
 constructor(tag){this.tag=tag;this.children=[];this.value='';this._text='';}
 set textContent(value){this._text=String(value);this.children=[];}
 get textContent(){return this._text+this.children.map(x=>x.textContent).join('');}
 set innerHTML(value){throw Error('Dynamic trade message must not use HTML parsing');}
 append(...children){this.children.push(...children);}
}
const elements=new Map();
const element=id=>{if(!elements.has(id))elements.set(id,new Node('div'));return elements.get(id);};
const attack='<img src=x onerror="globalThis.executed=true">';
const context={Date,Math,Number,isFinite,$:element,
 document:{createElement:tag=>new Node(tag),createTextNode:text=>({tag:'#text',textContent:String(text)})},
 lastPrice:100,A:{at:2},tradeMgmt:{},pushState:{},
 confirmedSignalDirection:()=> 'LONG',stopModel:()=>({stop:95,reason:'test'}),
 targetModel:()=>({target:110,rr:2,warning:attack}),
 displayStop:value=>String(value)+' '+attack,
 captureFibonacciMonitor:()=>({}),saveTradeMgmt:()=>{},renderPush:()=>{},syncPushPreferences:async()=>{},
 BobPush:{setActiveTrade:()=>({})},captureResearchSnapshot:()=>{},updateResearchPanel:()=>{}};
vm.createContext(context);
vm.runInContext(fragment('function tradeNotice(', 'async function activateTestTrade(')+
 fragment('async function setTradeEntry(', 'async function suggestStopUpdate('),context);
(async()=>{
 await vm.runInContext('setTradeEntry()',context);
 const output=element('stopUpdate');
 assert.equal(output.children.length,2);
 assert.equal(output.children[0].tag,'b');
 assert.equal(output.children[0].textContent,'Trade aktiv.');
 assert.equal(output.children[1].tag,'#text');
 assert(output.textContent.includes(attack));
 assert(output.textContent.includes('initialer Stop-Loss 95'));
 assert(output.textContent.includes('CRV-Ziel: 110'));
 assert.equal(context.executed,undefined);
 assert.equal(context.tradeMgmt.stop,95);
 console.log('Trade message renders untrusted labels as literal text, preserving state and heading');
})().catch(error=>{console.error(error);process.exitCode=1;});
