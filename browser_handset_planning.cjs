const {chromium}=require('playwright'),fs=require('fs'),assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.BOB_TEST_CHROMIUM||undefined,args:['--no-sandbox']});
 try{
  let state={ok:true,revision:0,config:null,result:null,resultFresh:false},writes=0;
  const page=await browser.newPage({viewport:{width:360,height:800}}),errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('https://bob.test/**',async route=>{
   if(route.request().method()==='POST'){
    const p=route.request().postDataJSON();
    if(p.action==='plan-save'){
     if(p.expectedRevision!==state.revision)return route.fulfill({status:400,json:{error:'Vorgaben wurden anderswo geändert. Neu laden.'}});
     writes++;state={...state,config:p.config,revision:state.revision+1};
    }
    return route.fulfill({json:state});
   }
   return route.fulfill({contentType:'text/html',body:'<meta name="viewport" content="width=device-width"><style>*{box-sizing:border-box}body{margin:8px}input,select{max-width:100%}button{max-width:100%;white-space:normal}</style><input id="trailAtr" value="1.8"><input id="minRR" value="2.5"><div id="dgTop3Out"></div>'});
  });
  async function open(){
   await page.goto('https://bob.test/');
   await page.addScriptTag({content:fs.readFileSync('manual_ranking_order.js','utf8')});
   await page.evaluate(()=>{window.BobProductAuditReport={listUploadedAt:'today'};window.BobManualTop3.render({approved:false},[],{});});
   await page.locator('[data-planning-status]').filter({hasText:/gespeichert/}).waitFor();
  }
  await open();
  assert.equal(await page.locator('#bobManualBudget').inputValue(),'');
  await page.locator('#bobManualBudget').fill('1000');
  await page.locator('#bobManualRisk').fill('100');
  await page.locator('[data-planning-save]').click();
  await page.locator('[data-planning-status]').filter({hasText:'dauerhaft gespeichert'}).waitFor();
  assert.equal(state.config.feesCHF,null);
  assert.equal(state.config.feeProfile,'unknown');
  await open();
  assert.equal(await page.locator('#bobManualFees').inputValue(),'');
  await page.locator('#bobManualFees').fill('0');
  await page.locator('[data-planning-save]').click();
  await page.locator('[data-planning-status]').filter({hasText:'dauerhaft gespeichert'}).waitFor();
  assert.deepEqual(state.config,{budgetCHF:1000,riskCHF:100,feesCHF:0,trailAtr:1.8,minRR:2.5,feeProfile:'unknown',fxMode:'unknown'});
  await open();
  assert.equal(await page.locator('#bobManualBudget').inputValue(),'1000');
  assert.equal(await page.locator('#bobManualFees').inputValue(),'0');
  state={...state,revision:state.revision+1,config:{...state.config,budgetCHF:900}};
  await page.locator('#bobManualBudget').fill('800');
  await page.locator('[data-planning-save]').click();
  await page.locator('[data-planning-status]').filter({hasText:'anderswo geändert'}).waitFor();
  assert.equal(writes,2);assert.equal(state.config.budgetCHF,900);
  assert.equal(await page.locator('#bobManualBudget').inputValue(),'800');
  await page.locator('[data-planning-load]').click();
  await page.waitForFunction(()=>document.querySelector('#bobManualBudget').value==='900');
  state.resultFresh=true;state.result={listUploadedAt:'today',available:0,conditionalAvailable:1,calculatedAt:Date.now(),items:[{
   isin:'DE000FG14AV8',available:false,modelStop:17.4,modelTarget:23.7,reasons:['Tarifeinstellung fehlt'],
   goldReference:{state:'available',unit:'USD/oz',entry:4200,stop:4170,target:4260,
    sourceAt:'2026-11-16T19:00:00+01:00',entrySuitable:false,
    productPriceApproved:false,modelTradeApproved:false},
   automaticScenarios:[{
    assumptions:['Schweizer Standardtarif angenommen','CHF-Konto mit AutoFX angenommen'],
    feeAssessment:{available:true,feesCHF:1.5},available:true,quantity:4,totalCHF:81.5,lossCHF:13.5,
    currency:'CHF',stop:17.4,riskUsagePct:45,
    entryWarning:'Kein Einstieg: Hindernis vor ausreichendem Chance-Risiko-Verhältnis. Nur Vergleichsrechnung.'}]}]};
  await page.locator('[data-planning-load]').click();
  await page.locator('[data-server-handset-plans]').filter({hasText:'Bedingte Rechnung'}).waitFor();
  assert.match(await page.locator('[data-server-handset-plans]').innerText(),/keine bestätigte Kontoeinstellung/);
  const planText=await page.locator('[data-server-handset-plans]').innerText();
  assert.match(planText,/Kein Einstieg/);
  assert.match(planText,/4 Stück/);
  assert.match(planText,/81\.50 CHF inkl\. Gebühren/);
  assert.match(planText,/Modellstopp 17\.4000 CHF/);
  assert.match(planText,/Modellziel 23\.7000 CHF/);
  assert.match(planText,/GOLD-Referenz \(USD\/oz, kein Produktkurs\)/);
  assert.match(planText,/Stopp 4[’']170\.00/);
  assert.match(planText,/Ziel 4[’']260\.00/);
  assert.match(planText,/Zielhindernis – Einstieg gesperrt/);
  assert.match(planText,/keine Kauf- oder Produktpreisfreigabe/);
  assert.match(planText,/Modellrisiko 13\.50 CHF \(45\.0 % des Risikobudgets\)/);
  assert.match(planText,/keine bestätigte Kontoeinstellung/);
  assert.equal(await page.locator('[data-server-handset-plans] button').count(),0);
  assert.equal(await page.locator('#bobFeeProfile').inputValue(),'unknown');
  assert.equal(writes,2);
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  // A temporary upstream 503 must recover while the market is ABWARTEN,
  // without a second user tap, broker interaction or a new page load.
  const recovery=await browser.newPage({viewport:{width:360,height:800}});
  const recoveryErrors=[],outside=[];
  recovery.on('pageerror',e=>recoveryErrors.push(e.message));
  let reportRequests=0;
  await recovery.clock.install({time:new Date()});
  const origin='https://bob-recovery.test';
  await recovery.route('**/*',async route=>{
   const u=new URL(route.request().url());
   if(u.origin!==origin){outside.push(u.href);return route.abort();}
   if(u.pathname==='/')return route.fulfill({contentType:'text/html',
    body:'<meta name="viewport" content="width=device-width"><div id="dgTop3Out"></div>'});
   if(u.pathname==='/api/degiro/audit'){
    reportRequests++;
    if(reportRequests===1)return route.fulfill({status:503,json:{status:'unavailable',items:[]}});
    const now=await recovery.evaluate(()=>Date.now());
    return route.fulfill({json:{status:'ok',lastCheckedAt:new Date(now-1000).toISOString(),
     listUploadedAt:new Date(now-60000).toISOString(),
     items:[{isin:'DE000FG14AV8',direction:'LONG',state:'analysis-evidence-complete'}]}});
   }
   if(route.request().method()==='POST')return route.fulfill({json:{ok:true,revision:0,config:null,result:null}});
   return route.fulfill({status:404,body:'Not found'});
  });
  await recovery.goto(origin+'/');
  await recovery.addScriptTag({content:fs.readFileSync('bob_audit_read_pool.js','utf8')});
  await recovery.addScriptTag({content:fs.readFileSync('manual_ranking_order.js','utf8')});
  await recovery.evaluate(()=>window.BobManualTop3.render({approved:false,direction:'WAIT'},[],{}));
  const recoveryStatus=recovery.locator('[data-sub-euro-status]');
  await recoveryStatus.filter({hasText:/503.*Automatischer erneuter Abruf/}).waitFor();
  assert.equal(reportRequests,1);
  await recovery.clock.fastForward(31000);
  await recoveryStatus.filter({hasText:/Produktbericht geladen.*1 Produkt/}).waitFor();
  assert.equal(reportRequests,2,'One shared recovery request, not one per view');
  assert((await recovery.locator('[data-manual-top3-status]').innerText()).includes('ABWARTEN'));
  assert.equal(await recovery.evaluate(()=>window.BobProductAuditReport.items.length),1);
  assert.equal(await recovery.locator('[data-copy-quantity]').isVisible(),false);
  assert.deepEqual(recoveryErrors,[]);
  assert.deepEqual(outside,[]);
  await recovery.close();

  assert.deepEqual(errors,[]);
  console.log('360px handset planning: explicit zero fees, save/reload, concurrent edit rejection, no silent writes, no overflow passed');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
