// Run Bob's actual dashboard analysis on the server; never duplicate its score formula.
const fs=require('fs'),vm=require('vm');
const LateEntry=require('./late_entry_guard.js');
const Risk=require('./risk_workspace.js');
const Opportunity=require('./entry_opportunity_study.js');
const PaperRisk=require('./paper_risk_reference.js');
const TwoCandle=require('./paper_two_candle_entry.js');
function evaluate(input, {render=false}={}){
 const noop=()=>{},elements=new Map(),canvas=new Proxy({},{get:()=>noop,set:()=>true});
 const element=id=>{if(!elements.has(id))elements.set(id,{value:({tf:input.timeframe||'15m',n:'200',account:'500',risk:'1',trailAtr:String(input.trailAtr||1.5),minRR:'2',displayCcy:'USD'})[id]||'',textContent:'',innerHTML:'',className:'',parentElement:{className:''},style:{},dataset:{},classList:{add:noop,remove:noop,toggle:noop},addEventListener:noop,setAttribute:noop,appendChild:noop,append:noop,selectedOptions:[{textContent:"15 Minuten"}],getContext:()=>canvas,getBoundingClientRect:()=>({width:800,height:300}),width:800,height:220});return elements.get(id);};
 const push={registered:false,general:false,trade:false,activeTrade:false};
 const env={input,render,console:{log:noop,warn:noop,info:noop,error:noop},document:{getElementById:element,querySelectorAll:()=>[],querySelector:()=>null,visibilityState:'hidden',addEventListener:noop,createTextNode:text=>({textContent:text}),createElement:()=>element('temp')},window:{addEventListener:noop},localStorage:{getItem:()=>null,setItem:noop},navigator:{},Notification:{permission:'denied'},BobPush:{state:()=>push,set:()=>push,setActiveTrade:()=>push,emit:async()=>false},BobDegiro:{riskModel:()=>({ok:false})},fetch:async()=>{throw Error('Headless analysis has no network access')},setTimeout:()=>0,clearTimeout:noop,setInterval:()=>0,AbortController,Date,Math,Number,JSON,URL,Blob,Promise};
 env.LateEntry=LateEntry; env.Opportunity=Opportunity; env.PaperRisk=PaperRisk; env.TwoCandle=TwoCandle;
 vm.createContext(env);
 const html=fs.readFileSync(__dirname+'/Bob.html','utf8');
 const script=[...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].find(m=>m[1].includes('function confirmedSignalDirection()'))[1];
 vm.runInContext(script,env,{timeout:3000});
 const result=vm.runInContext(`(()=>{
  // UI rendering repeatedly replays signal history and formats dates. None is
  // needed by the worker: retain the shared math and evaluate direction once.
  if(!render){draw=()=>{};renderCompactAnalysis=()=>{};renderExtraDirections=()=>{};updateQuick=()=>{};updateResearchPanel=()=>{};renderIntraday=()=>{};renderDecisionExplanation=()=>{};}
  const bundle=input.bundle||{},bars=bundle.history?.bars_by_tf||{},tf=input.timeframe||'15m';
  liveBundleCache=bundle;
  window.BobLearningPolicy=input.learningPolicy||bundle.learningPolicy||null;
  C=(bars[tf]||[]).filter(b=>!b.isOpen&&b.instrument==='XAU/USD').slice(-240);
  const spot=bundle.spots||{},price=Number(spot.xaus),at=Date.parse(spot.spot_price_as_of);
  const priceFresh=spot.is_genuine_xauusd_spot===true&&Number.isFinite(price)&&price>0&&Number.isFinite(at)&&Date.now()>=at&&Date.now()-at<=60000&&!spot.spot_error;
  const earlyWarning=earlyWarningContext(bundle);
  if(C.length<100)return {handsetPlans:{},handsetPlanRevision:input.handsetPlanRevision,earlyWarning,earlyImpulse:earlyImpulseContext(bundle),session:intradaySession(),ready:false,decisionReason:'Zu wenige abgeschlossene '+tf+'-Goldkerzen: '+C.length+'/100',price,priceFresh,dataAt:Number.isFinite(at)?at:null,direction:'NEUTRAL',mtf:'NEUTRAL'};
  const byTf=Object.fromEntries(['5m','15m','1h','4h'].map(t=>[t,timeframeScore((bars[t]||[]).filter(b=>b.instrument==='XAU/USD'),t)]));
  const hierarchy=buildMtfHierarchy(byTf,['5m','15m'].every(tf=>byTf[tf].available&&byTf[tf].fresh));
  MTF={...hierarchy,byTf,dirs:Object.values(byTf).map(x=>x.dir)};lastPrice=price>0?price:C.at(-1).close;
  analyze();
  const baseline=fiveMinuteConfirmation(bundle),trendContext=sustainedTrendContext(bundle);
  const direction=confirmedSignalDirection(),ready=A.ready&&analysisAgeWarnings().length===0;
  const confirmationAt=signalState.confirmationAt || (Number.isFinite(signalState.confirmedAt)?signalState.confirmedAt+300000:null);
  const entryTimingGate=LateEntry.check(bundle,direction,Date.now(),confirmationAt);
  const riskData=intradayRiskData(bundle);
  // Only isolated virtual hypotheses may use a shorter ORIGINAL 5m risk basis.
  // Main orders, trade monitoring, and user-facing live stop/target remain 15m.
  const paperRisk=PaperRisk.forPaper(bundle,Date.now(),riskData,atr);
  const context={spotFresh:priceFresh,spot:price,confirmationAt,...intradayTechnicalContext(bundle,signalState)};
  let suggestedStop=null,suggestedTarget=null,suggestedTargetPlan=null;
  if(ready&&priceFresh&&input.trade?.active){const stop=stopModel(input.trade.dir,price,A.at,input.trailAtr||1.5).stop;if(Number.isFinite(stop)&&stop>0){suggestedStop=stop;suggestedTargetPlan=targetModel(input.trade.dir,price,stop,2);suggestedTarget=suggestedTargetPlan.target;}}
  // Additional paper-only setup from the same checked evidence; never substitutes
  // the confirmed market signal, existing plan, active trade, or product gate.
  const earlyImpulse=earlyImpulseContext(bundle);
  let earlyPaperPlan=null,earlyPaperPlanReason=null;
  if(ready&&priceFresh&&earlyImpulse.available&&['LONG','SHORT'].includes(earlyImpulse.direction)
     &&!earlyImpulse.extensionRisk&&Number.isFinite(earlyImpulse.barAt)){
   const side=earlyImpulse.direction;
   const stop=stopModel(side,price,paperRisk.atr,input.trailAtr||1.5,paperRisk).stop;
   const targetPlan=Number.isFinite(stop)&&stop>0?targetModel(side,price,stop,2,paperRisk):{};
   earlyPaperPlanReason=targetPlan.entrySuitable===false?targetPlan.warning:
    !Number.isFinite(targetPlan.target)||targetPlan.target<=0?(targetPlan.reason||paperRisk.reason||'Kein gültiger Gold-Stop/Ziel-Plan berechenbar'):null;
   if(Number.isFinite(targetPlan.target)&&targetPlan.target>0&&targetPlan.entrySuitable!==false){
    earlyPaperPlan={kind:'candidate',direction:side,entry:price,stop,target:targetPlan.target,
      unit:'USD/oz',at:Date.now(),experimental:true,source:'early-impulse-paper-v1'};
   }
  }
  let warningPaperPlan=null,warningPaperPlanReason=null;
  if(ready&&priceFresh&&earlyWarning.available&&['LONG','SHORT'].includes(earlyWarning.direction)
     &&!earlyWarning.extensionRisk&&Number.isFinite(earlyWarning.signalBarAt)){
   const side=earlyWarning.direction;
   const stop=stopModel(side,price,paperRisk.atr,input.trailAtr||1.5,paperRisk).stop;
   const targetPlan=Number.isFinite(stop)&&stop>0?targetModel(side,price,stop,2,paperRisk):{};
   warningPaperPlanReason=targetPlan.entrySuitable===false?targetPlan.warning:
    !Number.isFinite(targetPlan.target)||targetPlan.target<=0?(targetPlan.reason||paperRisk.reason||'Kein gültiger Gold-Stop/Ziel-Plan berechenbar'):null;
   if(Number.isFinite(targetPlan.target)&&targetPlan.target>0&&targetPlan.entrySuitable!==false){
    warningPaperPlan={kind:'candidate',direction:side,entry:price,stop,target:targetPlan.target,
      unit:'USD/oz',at:Date.now(),experimental:true,source:'early-warning-paper-v2'};
   }
  }
  // The extra 1,000-EUR experiment has an independent two-closed-5m signal.
  // Nothing here changes confirmedSignalDirection(), main entry or live orders.
  const dmi=dmiContext(bundle);
  const paperTwoCandleEntry=TwoCandle.evaluate({
    bundle,now:Date.now(),ready,priceFresh,price,trendContext,
    dmi,paperRisk,
    makePlan:(side,entry,riskSource)=>{
      const stop=stopModel(side,entry,riskSource.atr,input.trailAtr||1.5,riskSource).stop;
      const target=Number.isFinite(stop)&&stop>0?
        targetModel(side,entry,stop,2,riskSource):{};
      return {stop,...target};
    }});
  let monitorPlan=null;
  if(ready&&priceFresh&&['LONG','SHORT'].includes(input.monitorDirection)){
   const side=input.monitorDirection,stop=stopModel(side,price,A.at,input.trailAtr||1.5).stop;
   const target=Number.isFinite(stop)&&stop>0?targetModel(side,price,stop,2).target:null;
   if(Number.isFinite(target)&&target>0)monitorPlan={direction:side,entry:price,stop,target,kind:'existing-purchase-monitor'};
  }
  function entryPlanFor(entryTimingGate,paperOnly=false){
  const fixed=paperOnly?paperRisk:riskData;
  // Stop and target are market-risk levels: calculate them independently of
  // the entry clock. A reference-only plan is NEVER a trade authorization.
  let plan=null,referencePlan=null,referenceFailure=null;
  let entryPlanState={state:'blocked',code:'ANALYSIS_NOT_READY',reason:analysisAgeWarnings().join(' · ')||'Analyse noch nicht bereit'};
  if(ready&&priceFresh&&['LONG','SHORT'].includes(direction)){
   const stop=stopModel(direction,price,fixed.atr,input.trailAtr||1.5,fixed).stop;
   const targetCheck=Number.isFinite(stop)&&stop>0?targetModel(direction,price,stop,2,fixed):{};
   const target=targetCheck.target;
   const geometry=Number.isFinite(price)&&price>0&&Number.isFinite(stop)&&stop>0&&
    Number.isFinite(target)&&target>0&&(direction==='LONG'?stop<price&&target>price:stop>price&&target<price);
   if(geometry){
    referencePlan={kind:'reference-only',direction,entry:price,stop,target,
      unit:'USD/oz',at:Date.now(),sourceAt:at,
      entrySuitable:targetCheck.entrySuitable!==false,
      warning:targetCheck.warning||null,entryApproved:false,productApproved:false,
      holdingWindowMinutes:[30,300]};
   }else referenceFailure=targetCheck.warning||targetCheck.reason||fixed.reason||'Stopp oder Ziel nicht gültig berechenbar';
  }
  if(ready&&!priceFresh)entryPlanState={state:'blocked',code:'SPOT_NOT_FRESH',reason:'Gold-Spot nicht aktuell bestätigt'};
  else if(ready&&priceFresh&&direction==='NEUTRAL')entryPlanState={state:'waiting',code:'DIRECTION_NOT_CONFIRMED',reason:signalState.reason||'Keine bestätigte Einstiegsrichtung'};
  else if(ready&&priceFresh&&!entryTimingGate.allowed)entryPlanState={state:'waiting',code:'ENTRY_TIMING',reason:entryTimingGate.reason};
  else if(ready&&priceFresh&&direction!=='NEUTRAL'){
   if(referencePlan&&referencePlan.entrySuitable){
    plan={...referencePlan,kind:'candidate',targetCheck:targetModel(direction,price,referencePlan.stop,2,fixed),
      entrySetup:entryTimingGate.setup||'confirmed-main'};
    entryPlanState={state:'ready',code:entryTimingGate.freshContinuation?'FRESH_5M_CONTINUATION':'PLAN_READY',
      reason:entryTimingGate.freshContinuation?'Neuer geschlossener Folgeimpuls bestätigt; Produkt- und KO-Nachweise separat erforderlich':'Aktueller technischer Einstiegsplan vorhanden'};
   }else entryPlanState={state:'blocked',code:referencePlan?'TARGET_OBSTACLE':'RISK_PLAN_UNAVAILABLE',
     reason:referencePlan?.warning||referenceFailure||'Kein geeigneter Stop-/Zielplan für neuen Einstieg'};
  }
  return {plan,referencePlan,referenceFailure,entryPlanState,entryTimingGate};
  }
  let {plan,referencePlan,entryPlanState}=entryPlanFor(entryTimingGate);
  const paperNoEmaEntry=entryPlanFor(LateEntry.checkPaperNoEma(bundle,direction,Date.now(),confirmationAt),true);
   // Only the named 800/1000 EUR November PAPER ledgers consume these
   // prospective variants. Do not mutate main, push or other paper decisions.
   const paperCampaignEntries={};
   for(const profile of ['trend800nov','normal1000nov']){
    const source=profile==='trend800nov'?'campaign-800-entry-v1':'campaign-1000-entry-v1';
    try{
    const gate=LateEntry.checkPaperCampaign(bundle,direction,Date.now(),confirmationAt,profile);
    const computed=entryPlanFor(gate,true);
    const plan=!input.trade?.active&&computed.plan?
      {...computed.plan,experimental:true,source}:null;
    // Prepare an auditable stop/target before timing approval. It is never
    // an entry permission and never substitutes for an observed quote.
    // Preserve a separate, non-executable plan even when timing (or target
    // suitability) prevents entry; do not invent absent source levels.
    const preparedPlan=!input.trade?.active&&computed.referencePlan&&!plan?
      {...computed.referencePlan,source}:null;
    let preparationReason=computed.entryPlanState.reason;
    if(preparedPlan?.entrySuitable===false)
      preparationReason=preparedPlan.warning||'Zielhindernis: kein geeigneter Einstieg';
    else if(!plan&&!preparedPlan)
      preparationReason=computed.referenceFailure||preparationReason;
    paperCampaignEntries[profile]={version:'campaign-entry-v1',paperOnly:true,
      profile,source,gate,plan,entryPlanState:computed.entryPlanState,
      preparation:{plan:preparedPlan,entryApproved:false,productApproved:false,
        reason:preparationReason}};
    }catch(_){
      // A paper-only hypothesis must NEVER take down Bob's live evaluator.
      paperCampaignEntries[profile]={version:'campaign-entry-v1',paperOnly:true,
        profile,source,gate:{paperOnly:true,paperProfile:profile,allowed:false},
        plan:null,entryPlanState:{state:'blocked',reason:'Papier-Einstiegsauswertung nicht verfügbar'},
        preparation:{plan:null,entryApproved:false,productApproved:false,
          reason:'Papier-Einstiegsauswertung nicht verfügbar'}};
    }
   }
  // Separate prospective paper plan: only EMA distance changes, never live approval.
  const relaxedGate=LateEntry.checkPaper25(bundle,direction,Date.now(),confirmationAt);
  let relaxedPlan=null,relaxedReason=relaxedGate.reason;
  if(ready&&priceFresh&&direction!=='NEUTRAL'&&relaxedGate.allowed&&!input.trade?.active){
   const stop=stopModel(direction,price,paperRisk.atr,input.trailAtr||1.5,paperRisk).stop;
   const targetPlan=Number.isFinite(stop)&&stop>0?targetModel(direction,price,stop,2,paperRisk):{};
   if(Number.isFinite(stop)&&stop>0&&Number.isFinite(targetPlan.target)&&targetPlan.target>0&&targetPlan.entrySuitable!==false){
    relaxedPlan={targetCheck:targetPlan,entrySuitable:targetPlan.entrySuitable,kind:'candidate',direction,
     entry:price,stop,target:targetPlan.target,unit:'USD/oz',at:Date.now(),experimental:true,
     source:'ema25-paper-v1',entrySetup:relaxedGate.setup,holdingWindowMinutes:[30,300]};
   }else relaxedReason=targetPlan.warning||targetPlan.reason||paperRisk.reason||'Stopp oder Ziel nicht gültig berechenbar';
  }
  let entryOpportunityStudy;
  try { entryOpportunityStudy=Opportunity.evaluate({bundle,direction,now:Date.now(),confirmationAt,
    ready:ready&&priceFresh&&intradaySession().entryAllowed&&!input.trade?.active,
    rawReason:signalState.reason, riskData,
    makePlan:(side)=>{const stop=stopModel(side,price,A.at,input.trailAtr||1.5).stop;
      return {entry:price,stop,...targetModel(side,price,stop,2)};}});
  } catch (_) {entryOpportunityStudy={version:Opportunity.VERSION,status:'unavailable',comparisonOnly:true,realOrders:false};}
  const relaxedPaper={version:'ema25-paper-v1',paperOnly:true,gate:relaxedGate,plan:relaxedPlan,reason:relaxedReason};
  if(input.trade?.active&&['entry','stop','target'].every(k=>Number.isFinite(input.trade[k])&&input.trade[k]>0))plan={kind:'active-monitor',direction:input.trade.dir,entry:input.trade.entry,stop:input.trade.stop,target:input.trade.target,unit:'USD/oz',at:Date.now(),isin:input.trade.product?.isin||null};
  if(plan?.kind==='active-monitor')entryPlanState={state:'monitoring',code:'ACTIVE_TRADE',reason:'Bestehenden Trade überwachen; keine neue Einstiegsfreigabe'};
  const preparationPlan=warningPaperPlan||earlyPaperPlan;
  const entryPreparation={state:preparationPlan?'prepared':'waiting',direction:preparationPlan?.direction||earlyWarning.direction,
   sourceAt:Number.isFinite(at)?at:null,signalBarAt:earlyWarning.signalBarAt||earlyImpulse.barAt||null,
   reason:preparationPlan?'Vorwarn-Plan vorbereitet; Bestätigung und aktuelle Produktnachweise bleiben erforderlich':warningPaperPlanReason||earlyPaperPlanReason||earlyWarning.reason,
   plan:preparationPlan,entryApproved:false,productApproved:false,positionSize:null};
  // Product scenarios use the same technical engines but never change the
  // signal/portfolio analysis settings or promote a scenario to an entry.
  const handsetPlans={};
  if(input.handsetPlanSettings){
   const trail=$('trailAtr').value,rr=$('minRR').value;
   try{
    $('trailAtr').value=String(input.handsetPlanSettings.trailAtr||1.5);
    $('minRR').value=String(input.handsetPlanSettings.minRR||2);
    for(const side of ['LONG','SHORT']){
     const {spots,...plan}=productMarketPlan(side);
     // Read-only product/KO comparison may use the separately verified 5m
     // paper risk basis, but cannot create a live entry or executable quote.
     if(!plan.available&&!riskData.available&&paperRisk.available&&priceFresh){
      const previewStop=stopModel(side,price,paperRisk.atr,+($('trailAtr').value||1.5),paperRisk);
      const previewTarget=previewStop.stop>0?
       targetModel(side,price,previewStop.stop,+($('minRR').value||2),paperRisk):{};
      if(previewStop.stop>0&&previewTarget.target>0&&
         (side==='LONG'?previewStop.stop<price&&previewTarget.target>price:
                        previewStop.stop>price&&previewTarget.target<price)){
       handsetPlans[side]={available:true,direction:side,entry:price,
        stop:previewStop.stop,target:previewTarget.target,atr:paperRisk.atr,
        at:spot.spot_price_as_of,sourceAt:paperRisk.sourceAt,
        entrySuitable:previewTarget.entrySuitable!==false,
        paperOnly:true,modelReferenceOnly:true,entryApproved:false,
        productApproved:false,copyAllowed:false,executable:false,
        riskTimeframe:paperRisk.timeframe,riskBasis:paperRisk.basis,
        reason:'Nur 5m-Originalkerzen-Modellreferenz; keine Handelsfreigabe'};
       continue;
      }
     }
     handsetPlans[side]=plan;
    }
   }catch(_){handsetPlans.LONG={available:false};handsetPlans.SHORT={available:false};}
   finally{$('trailAtr').value=trail;$('minRR').value=rr;}
  }
  return {handsetPlans,handsetPlanRevision:input.handsetPlanRevision,paperTwoCandleEntry,entryOpportunityStudy,paperNoEmaEntry,paperCampaignEntries,relaxedPaper,paperRiskReference:{available:paperRisk.available,paperOnly:true,basis:paperRisk.basis,timeframe:paperRisk.timeframe,confirmedBars:paperRisk.confirmedBars||null,sourceAt:paperRisk.sourceAt||null,reason:paperRisk.reason},entryPlanState,referencePlan,entryPreparation,monitorPlan,entryTimingGate,entryTiming:signalState.entryTiming||'five-minute-confirmation',confirmationAt:signalState.confirmationAt||null,baseDirection:signalState.baseDirection||direction,learningPolicy:signalState.learningPolicy,dmi,continuedPlan:continuedTradePlan(input.trade,bundle),fx:bundle.spots?.usd_eur_meta||null,fxByCurrency:{EUR:bundle.spots?.usd_eur_meta||null,CHF:bundle.spots?.usd_chf_meta||null},marketReview:bundle.marketReview||null,plan,trendContext,earlyImpulse,earlyWarning,warningPaperPlan,warningPaperPlanReason,earlyPaperPlan,earlyPaperPlanReason,comparisonBaseline:{ruleVersion:'intraday-responsive-v6',direction:intradaySession().entryAllowed?baseline.dir:'NEUTRAL',shadowDirection:intradaySession().entryAllowed?baseline.shadowDirection:'NEUTRAL',decisionReason:baseline.reason},analysisSnapshot:{timeframe:tf,...A,mtf:MTF,closedInputBars:C.length,firstInputOpenTime:C[0]?.openTime,lastInputOpenTime:C.at(-1)?.openTime,inputSource:C.at(-1)?.source??null},minuteEntry:minuteEntryContext(bundle,signalState),entryQuality:intradayEntryContext(bundle,signalState),ruleVersion:'intraday-trend-follow-v7',session:intradaySession(),intraday:intradayState(bundle,input.trade),analysisWarnings:analysisAgeWarnings(),ready,price,priceFresh,dataAt:Number.isFinite(at)?at:null,direction,mtf:MTF.overall,score:A.score,atr:riskData.available?riskData.atr:null,macd:A.macd,signal:A.sig,suggestedStop,suggestedTarget,suggestedTargetPlan,analysisBarAt:signalState.lastAt??C.at(-1)?.openTime,shadowDirection:signalState.shadowDirection,decisionReason:signalState.reason,context};
 })()`,env,{timeout:8000});
 if(input.riskEnabled===true||input.riskMarketEnabled===true){
  const clock=Date.now(),signal=Risk.analyze(input.bundle,clock);
  result.risk=Risk.advance(input.riskPrevious,{
   enabled:true,general:input.riskGeneral===true&&(input.riskMarketEnabled??input.riskEnabled)===true,tradeEnabled:input.riskTrade===true&&input.riskEnabled===true,
   entryAllowed:input.riskEntryAllowed===true,trade:input.trade},signal,clock);
 }
 return result;
}
module.exports={evaluate};
if(require.main===module){try{process.stdout.write(JSON.stringify(evaluate(JSON.parse(fs.readFileSync(0,'utf8')))));}catch(e){process.stderr.write(JSON.stringify({name:e.name,message:String(e.message).slice(0,200),frames:String(e.stack).split('\n').filter(x=>/^\s+at /.test(x)).slice(0,3)}));process.exitCode=1;}}



