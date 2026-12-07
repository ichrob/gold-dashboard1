import {DAY,MIN as MINUTE} from './aurum_shadow.mjs';
import {selectNearest} from './aurum_stream.mjs';
async function streamTests(){
  let count=0;const check=(ok,msg)=>{if(!ok)throw Error(msg);count++;};
  const raw=Array.from({length:80},(_,d)=>Array.from({length:4},(_,i)=>({day:d,decisionAt:d*DAY+i*MINUTE,vector:[(d%31)/100+i*.001,0]}))).flat();
  const validate=r=>{if(!r||!Array.isArray(r.vector)||r.vector.length!==2||r.day!==Math.floor(r.decisionAt/DAY))throw Error("bad test record");};
  const actual=await selectNearest(raw,[0,0],100*DAY,validate);
  const reference=raw.filter((_,i)=>i%4===0).sort((a,b)=>a.vector[0]-b.vector[0]||a.decisionAt-b.decisionAt).slice(0,48);
  check(JSON.stringify(actual)===JSON.stringify(reference),"stream agrees with full ranking");
  check(actual.length===48&&new Set(actual.map(r=>r.day)).size===48,"bounded distinct days");
  check((await selectNearest(raw,[0,0],10*DAY,validate)).length===10,"current day excluded");
  for(const bad of [[...raw,raw[0]],[raw[0],{...raw[1],vector:[]}]]){
    let threw=false;try{await selectNearest(bad,[0,0],100*DAY,validate);}catch(e){threw=true;}check(threw,"bad stream rejected");
  }
  async function* source(){for(const r of raw)yield r;}
  check(JSON.stringify(await selectNearest(source(),[0,0],100*DAY,validate))===JSON.stringify(actual),"async stream equivalent");
  return count;
}
console.log('AURUM streaming assertions passed: '+await streamTests());
