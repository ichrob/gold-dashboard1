from pathlib import Path
import shutil
root=Path(__file__).parent
active=root/'active'; out=root/'candidate'
if out.exists(): shutil.rmtree(out)
shutil.copytree(active,out)
def replace(s,old,new,n=1):
    assert s.count(old)==n,(old[:100],s.count(old),n)
    return s.replace(old,new)
def edit(path,changes):
    p=out/path;s=p.read_text()
    for item in changes:s=replace(s,*item)
    p.write_text(s)
policy="""// Staged candidate; activation requires the same explicit flag on both workers.
export const LEGACY='classic-model-price-20261210';
export const NEXT='classic-model-price-20261218-epoch2';
export const CUTOVER=Date.UTC(2026,11,18,7,0,0);
export function expectedCampaign(env,minute){
 if(!Number.isSafeInteger(minute)||minute<=0||minute%60000)throw Error('epoch clock');
 const flag=env.CLASSIC_NEW_EPOCH;
 if(flag===undefined||flag==='0')return LEGACY;
 if(flag!=='1')throw Error('epoch flag');
 return minute<CUTOVER?LEGACY:NEXT;
}
export function packetCampaign(env,p){
 if(!p||typeof p!=='object'||Array.isArray(p))throw Error('epoch envelope');
 const e=expectedCampaign(env,p.scheduledTime);
 if(e===LEGACY&&(Object.keys(p).length!==1||!Object.hasOwn(p,'scheduledTime')))throw Error('legacy envelope');
 if(e===NEXT&&(Object.keys(p).length!==2||p.campaign!==NEXT||!Object.hasOwn(p,'scheduledTime')))throw Error('new epoch envelope');
 return e;
}
export function dispatchPacket(env,minute){
 const e=expectedCampaign(env,minute);
 return e===LEGACY?{scheduledTime:minute}:{scheduledTime:minute,campaign:e};
}
export function genesisFlat(plan,profiles,capital,ends,now,goldAt){
 const keys=Object.keys(plan.state?.accounts??{});
 return keys.length===profiles.length&&Object.keys(plan.events??{}).length===profiles.length&&profiles.every((p,i)=>{
   const a=plan.state.accounts[p];
   return a?.profile===p&&a.initialCapital===capital[i]&&a.cash===capital[i]&&a.equity===capital[i]&&
   a.realized===0&&a.fees===0&&a.entries===0&&a.exits===0&&a.unknown===0&&a.position===null&&
   a.endAt===ends[p]&&a.checkedAt===now&&a.lastGoldAt===goldAt&&Array.isArray(plan.events[p])&&plan.events[p].length===0;
 });
}
"""
for worker in ('bob-classic-paper','bob-source-state'):
 (out/worker/'epoch-policy.mjs').write_text(policy)
# Python compute: preserve source clock in actual genesis.
src=(active/'bob-classic-model'/'model_price_plan.py').read_text()
for old,new in [('CAMPAIGN = "classic-model-price-20261210"\n', 'CAMPAIGN = "classic-model-price-20261210"\nNEXT_CAMPAIGN = "classic-model-price-20261218-epoch2"  # draft, not activated\n\ndef campaign_identity(packet):\n    value = packet.get("campaign", CAMPAIGN)\n    if type(value) is not str or value not in (CAMPAIGN, NEXT_CAMPAIGN):\n        raise ValueError("campaign identity")\n    return value\n'), ('def initialize(start, ends):\n', 'def initialize(start, ends, campaign=CAMPAIGN):\n    if campaign not in (CAMPAIGN, NEXT_CAMPAIGN):\n        raise ValueError("campaign identity")\n'), ('    return {"campaign": CAMPAIGN, "version": VERSION, "startAt": start, "lastMinute": None,\n', '    return {"campaign": campaign, "version": VERSION, "startAt": start, "lastMinute": None,\n'), ('def process_account(a, market, held_market, terms, rate, now):\n', 'def process_account(a, market, held_market, terms, rate, now, campaign=CAMPAIGN):\n'), ('    ident = hashlib.sha256(json.dumps([CAMPAIGN,a["profile"],key,isin],sort_keys=True).encode()).hexdigest()\n', '    ident = hashlib.sha256(json.dumps([campaign,a["profile"],key,isin],sort_keys=True).encode()).hexdigest()\n'), ('    if set(packet) != {"state","ends","scheduledTime","sample","terms","fx"}:\n', '    required = {"state","ends","scheduledTime","sample","terms","fx"}\n    if set(packet) not in (required, required | {"campaign"}):\n'), ('        raise ValueError("model packet shape")\n', '        raise ValueError("model packet shape")\n    campaign = campaign_identity(packet)\n'), ('    state = copy.deepcopy(packet["state"]) if packet["state"] is not None else initialize(now,packet["ends"])\n    if (state.get("campaign") != CAMPAIGN or state.get("version")!=VERSION or state.get("modelOnly") is not True\n', '    state = copy.deepcopy(packet["state"]) if packet["state"] is not None else initialize(now,packet["ends"],campaign)\n    if (state.get("campaign") != campaign or state.get("version")!=VERSION or state.get("modelOnly") is not True\n'), ('    events = {}\n', '    events = {}\n    genesis = packet["state"] is None and campaign == NEXT_CAMPAIGN\n'), ('        events[p] = process_account(a,market,sample["monitoring"].get(p),usable,fx["rate"],now)\n', '        # First new-epoch receipt is deliberately flat, so starting balance is\n        # independently verifiable before any modeled order. Subsequent ticks\n        # call the unchanged original strategy and all original input gates.\n        events[p] = [] if genesis else process_account(a,market,sample["monitoring"].get(p),usable,fx["rate"],now,campaign)\n        if genesis:\n            a["checkedAt"] = now\n            a["reason"] = "new-epoch-genesis-flat"\n'), ('    return {"campaign": CAMPAIGN, "version": VERSION, "modelOnly":True,"realOrders":False,\n', '    return {"campaign": campaign, "version": VERSION, "modelOnly":True,"realOrders":False,\n')]: src=replace(src,old,new)
src=replace(src,'a["checkedAt"] = now\n            a["reason"]','a["checkedAt"] = now\n            a["lastGoldAt"] = at\n            a["reason"]')
(out/'bob-classic-model'/'model_price_plan.py').write_text(src)
edit(Path('bob-classic-paper/model-price-ledger.mjs'),[
 ("export const modelCampaign='classic-model-price-20261210';","import {LEGACY as modelCampaign,NEXT,expectedCampaign,genesisFlat} from './epoch-policy.mjs';\nexport {modelCampaign};"),
 ("const reply=(scheduledTime,status,rest={},http=200)=>Response.json({campaign:modelCampaign,modelOnly:true,realOrders:false,scheduledTime,status,...rest},{status:http,headers:header});",""),
 ("function rollingContinuation(state,minute){","function rollingContinuation(state,minute,campaign){"),
 ('state.campaign!=="classic-model-price-20261210"','state.campaign!==campaign'),
 ('state.startAt>state.lastMinute','(campaign===NEXT?state.startAt>=state.lastMinute+60000:state.startAt>state.lastMinute)'),
 ('lastAttemptOnly=false,originalHandoff=false}={}){','lastAttemptOnly=false,originalHandoff=false,campaign=modelCampaign}={}){\n  const reply=(scheduledTime,status,rest={},http=200)=>Response.json({campaign,modelOnly:true,realOrders:false,scheduledTime,status,...rest},{status:http,headers:header});\n  if(expectedCampaign(env,scheduledTime)!==campaign)throw Error("epoch mismatch");'),
 ("  if(already)return reply(scheduledTime,'model-duplicate',JSON.parse(already.receipt));","  if(already){const saved=JSON.parse(already.receipt);if(campaign===NEXT&&saved.campaign!==campaign)throw Error('epoch receipt mismatch');return reply(scheduledTime,'model-duplicate',saved);}"),
 ("  const state=previous?JSON.parse(previous.payload):null;","  const state=previous?JSON.parse(previous.payload):null;\n  if(state&&state.campaign!==campaign)throw Error('epoch ledger mismatch');"),
 ("rollingContinuation(state,scheduledTime)","rollingContinuation(state,scheduledTime,campaign)"),
 ("const ends=modelState?Object.fromEntries(Object.entries(modelState.accounts).map(([p,a])=>[p,a.endAt])):originalClassicEnds(sample.now);","const ends=modelState?Object.fromEntries(Object.entries(modelState.accounts).map(([p,a])=>[p,a.endAt])):campaign===NEXT?Object.fromEntries(classicProfiles.map(p=>[p,sample.now+30*86400000])):originalClassicEnds(sample.now);"),
 ("callModel({state:modelState,ends,scheduledTime,sample,terms,fx:fxValue})","callModel({state:modelState,ends,scheduledTime,sample,terms,fx:fxValue,...(campaign===NEXT?{campaign}:{})})"),
 ("plan.campaign!==modelCampaign","plan.campaign!==campaign"),
 ("plan.state?.campaign!==modelCampaign","plan.state?.campaign!==campaign"),
 ("  const payload=JSON.stringify(plan.state),sha=await digest(payload);","  if(campaign===NEXT&&!previous&&!genesisFlat(plan,classicProfiles,[800,1000,3000,5000,1000,1000,1000,1000],ends,sample.now,plan.goldAt))return researchWait('waiting-compute',{reason:'epoch-genesis-not-flat'});\n  const payload=JSON.stringify(plan.state),sha=await digest(payload);"),
 ("JSON.stringify({sample,terms,fx:fxValue,...(continuation.extensions.length","JSON.stringify({sample,terms,fx:fxValue,...(campaign===NEXT?{campaign}:{}),...(continuation.extensions.length"),
 ("const summary={checked:8,","const summary={...(campaign===NEXT?{campaign,genesis:!previous}:{}),checked:8,"),
 ("if(original.checked!==8||!validSha(row.sha)","if((campaign===NEXT&&original.campaign!==campaign)||original.checked!==8||!validSha(row.sha)"),
 ("lastAttemptOnly:true,originalHandoff});","lastAttemptOnly:true,originalHandoff,campaign});")
])
edit(Path('bob-classic-paper/worker.mjs'),[
 ("import {modelPriceTick,modelCampaign} from './model-price-ledger.mjs';","import {modelPriceTick} from './model-price-ledger.mjs';\nimport {packetCampaign,LEGACY} from './epoch-policy.mjs';"),
 ("if(Object.keys(v).length!==1)return new Response(null,{status:400});","const campaign=packetCampaign(this.env,v);\n        if(this.ctx.id.toString()!==this.env.CLASSIC_LEDGER.idFromName(campaign).toString())return new Response(null,{status:409});"),
 ("{originalHandoff:emaEnabled(this.env)","{campaign,originalHandoff:campaign===LEGACY&&emaEnabled(this.env)"),
 ("return env.CLASSIC_LEDGER.get(env.CLASSIC_LEDGER.idFromName(modelCampaign)).fetch(","let campaign;try{campaign=packetCampaign(env,JSON.parse(new TextDecoder().decode(body)));}catch{return new Response(null,{status:409});}\n      return env.CLASSIC_LEDGER.get(env.CLASSIC_LEDGER.idFromName(campaign)).fetch(")
])
edit(Path('bob-source-state/classic-dispatch.mjs'),[
 ("import {classicTradingMinute} from './classic-clock.mjs';","import {classicTradingMinute} from './classic-clock.mjs';\nimport {expectedCampaign,dispatchPacket,LEGACY} from './epoch-policy.mjs';"),
 ("const wantOriginal=modeled&&emaEnabled(env)","const campaign=modeled?expectedCampaign(env,scheduledTime):null;\n  const wantOriginal=modeled&&campaign===LEGACY&&emaEnabled(env)"),
 ("body:JSON.stringify({scheduledTime})","body:JSON.stringify(modeled?dispatchPacket(env,scheduledTime):{scheduledTime})"),
 ("result?.campaign!=='classic-model-price-20261210'","result?.campaign!==campaign"),
])
edit(Path('bob-source-state/learning-pair.mjs'),[
 ("// Private handoff of an already committed paper evaluation. No provider calls.","// Private handoff of an already committed paper evaluation. No provider calls.\nimport {LEGACY,NEXT} from './epoch-policy.mjs';"),
 ("result.campaign!=='classic-model-price-20261210'","![LEGACY,NEXT].includes(result.campaign)"),
 ("ledgerSha:result.receiptSha,","ledgerSha:result.receiptSha,...(result.campaign===NEXT?{campaign:result.campaign}:{}),")
])
edit(Path('bob-source-state/worker.mjs'),[
 ("async function archiveClassicGap(env,minute,result){","import {expectedCampaign} from './epoch-policy.mjs';\nasync function archiveClassicGap(env,minute,result){"),
 ("if(!Number.isSafeInteger(minute)||minute%60000||result.modelOnly!==true","if(!Number.isSafeInteger(minute)||minute%60000||result.campaign!==expectedCampaign(env,minute)||result.modelOnly!==true"),
 ("campaign:'classic-model-price-20261210',minute,reconstructedAt","campaign:result.campaign,minute,reconstructedAt"),
 ("const key='research/classic-model-price-20261210/automatic-gaps/'+minute+'.json';","const key='research/'+result.campaign+'/automatic-gaps/'+minute+'.json';"),
 ("console.log('BOB_MODEL_PRICE_TICK',{scheduledTime,status:result.status","console.log('BOB_MODEL_PRICE_TICK',{scheduledTime,campaign:result.campaign,genesis:result.genesis,status:result.status")
])
