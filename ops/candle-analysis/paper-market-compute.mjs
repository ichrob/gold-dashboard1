import {paperInput,readClassicTrades} from './paper-input.mjs';

const routerOrigin='https://analysis.internal';
const objectOrigin='https://analysis-compute.internal';
const versionPattern=/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const versionHeader='X-Bob-Classic-Input-Version';
const computeHeader='X-Bob-Classic-Market-Compute';
const noStore={'Cache-Control':'private, no-store'};
const empty=(status)=>new Response(null,{status,headers:noStore});
const codes=new Set(['missing trades','oversized trades','invalid trades',
  'spot-unavailable','spot-oversize','backup-spot-unavailable','classic-policy-source',
  'classic-policy-protocol','classic-history-length','classic-history-invalid','classic-history-stale',
  'signal-unavailable','series-mismatch','series-digest','series-missing',
  'classic-policy-unavailable','classic-input-expired','model-fx-clock-invalid','model-spot-fx-not-aligned']);

function route(request,origin) {
  const url=new URL(request.url);
  if(url.origin!==origin||url.search||url.hash)return null;
  if(url.pathname==='/paper-input'&&request.method==='GET')return {path:url.pathname,classic:false};
  if(url.pathname==='/classic-input'&&['POST','GET'].includes(request.method))
    return {path:url.pathname,classic:true};
  return null;
}
function inputVersion(request,env) {
  const actual=env.CF_VERSION_METADATA?.id;
  return typeof actual==='string'&&versionPattern.test(actual)&&
    request.headers.get(versionHeader)===actual?actual:null;
}
// This method runs inside the named nonfinancial Durable Object for Classic.
// The legacy paper-input handler can use the same compute object when bound;
// its previously deployed direct behavior is retained while the binding is off.
async function respond(request,env,selected,evaluate,durable) {
  const version=selected.classic?inputVersion(request,env):null;
  if(selected.classic&&(!durable||!version))return empty(409);
  let trades;
  if(request.method==='POST'){
    try{trades=await readClassicTrades(request);}
    catch{return empty(400);}
  }
  const fxHeader=request.headers.get('X-Bob-Model-Fx-At');
  const modelFxAt=fxHeader===null?null:fxHeader.split(',').map(Number);
  if(fxHeader!==null&&(!selected.classic||request.method!=='POST'||!/^\d{13}(,\d{13}){0,3}$/.test(fxHeader)||
      new Set(modelFxAt).size!==modelFxAt.length||modelFxAt.some(t=>!Number.isSafeInteger(t)||t>Date.now()||Date.now()-t>60000)))return empty(400);
  try {
    const sample=await paperInput(env.DB.withSession('first-primary'),evaluate,
      {classic:selected.classic,trades,modelFxAt});
    const headers={...noStore,...(version?{[versionHeader]:version,[computeHeader]:'sqlite-do-v1'}:{})};
    return Response.json(sample,{headers});
  } catch(error) {
    // Only fixed original failure codes; never quotes, trades, SQL, or secrets.
    console.warn('BOB_PAPER_MARKET_COMPUTE',{code:codes.has(error?.message)?error.message:'input-unavailable'});
    if(modelFxAt!==null)return new Response(null,{status:503,headers:{...noStore,'X-Bob-Model-Input-Code':codes.has(error?.message)?error.message:'input-unavailable'}});
    return empty(503);
  }
}

export async function computePaperMarket(request,env,evaluate) {
  const selected=route(request,objectOrigin);
  if(!selected)return empty(404);
  return respond(request,env,selected,evaluate,true);
}

export async function dispatchPaperMarket(request,env,evaluate) {
  const selected=route(request,routerOrigin);
  if(!selected)return empty(404);
  if(selected.classic&&!inputVersion(request,env))return empty(409);
  const namespace=env.PAPER_MARKET_COMPUTE;
  if(!namespace) {
    // Classic must never fall back to the measured-over-budget HTTP CPU path.
    if(selected.classic)return empty(503);
    return respond(request,env,selected,evaluate,false);
  }
  try {
    const stub=namespace.get(namespace.idFromName('paper-market-compute-v1'));
    // Stream the original private request into the compute object. No D1 read,
    // parsing, hashing, signal calculation or response serialization here.
    return await stub.fetch(new Request(objectOrigin+selected.path,request));
  } catch {
    return empty(503);
  }
}
