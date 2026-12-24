const CACHE_VERSION = "bob-shell-v28";
const RECEIPT_CACHE = "bob-push-receipt-queue-v1";

self.addEventListener("install", event => { self.skipWaiting(); });
self.addEventListener("activate", event => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter(key => key.startsWith("bob-") && key !== CACHE_VERSION && key !== "bob-push-settings" && key !== RECEIPT_CACHE).map(key => caches.delete(key)));
    await self.clients.claim();
    await flushQueuedReceipts();
  })());
});

// Browser showNotification() success is NOT proof of the Android notification
// tray; only a real notificationclick may create a clicked receipt. Cache
// transient failures so a click is not lost merely because the network is down.
function validReceipt(details, receiptState) {
  const id = details?.receiptId, proof = details?.receiptProof, exp = details?.receiptExpiry;
  if (typeof id !== 'string' || !/^[0-9a-f]{32}$/.test(id) ||
      typeof proof !== 'string' || !/^[0-9a-f]{64}$/.test(proof) ||
      !Number.isSafeInteger(exp) || exp * 1000 < Date.now() ||
      !['show-resolved', 'clicked'].includes(receiptState)) return null;
  return {receiptId:id, receiptExpiry:exp, receiptProof:proof, receiptState};
}
function receiptKey(receipt) {
  return '/__bob_pending_push_receipt__/' + receipt.receiptId + '/' + receipt.receiptState;
}
const RECEIPT_REQUEST_MS = 5000;
const RECEIPT_FLUSH_MS = 8000;
const receiptRequests = new Map();
let receiptFlush = null;

// A temporarily unreachable journal must not hold the push event open or
// generate repeated requests for the very same unconfirmed browser receipt.
function persistReceipt(receipt, remaining = RECEIPT_REQUEST_MS) {
  const key = receiptKey(receipt);
  if (receiptRequests.has(key)) return receiptRequests.get(key);
  const work = (async () => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), Math.min(RECEIPT_REQUEST_MS, remaining));
    try {
      const response = await fetch('/api/push/device-receipt', {
        method:'POST', credentials:'omit', cache:'no-store', signal:controller.signal,
        headers:{'Content-Type':'application/json'},
        body:JSON.stringify(receipt)
      });
      if (response.status === 400) return 'rejected'; // keep, but don't starve other queued receipts
      if (response.status !== 200) return 'retry'; // 202 is not durable
      const result = await response.json();
      return result?.stored === true ? 'stored' : 'retry';
    } catch (_) { return 'retry'; }
    finally { clearTimeout(timer); }
  })();
  receiptRequests.set(key, work);
  return work.finally(() => { if (receiptRequests.get(key) === work) receiptRequests.delete(key); });
}

async function trimReceiptCache(cache) {
  const keys = await cache.keys();
  // Preserve the existing bounded queue; evicted items are not evidence.
  if (keys.length > 128) {
    for (const key of keys.slice(0, keys.length - 128)) await cache.delete(key);
  }
}

function flushQueuedReceipts(cache = null, skipKey = null) {
  if (receiptFlush) return receiptFlush;
  const work = (async () => {
    try {
      cache = cache || await caches.open(RECEIPT_CACHE);
      await trimReceiptCache(cache);
      // The direct attempt already handled this claim in the current wake.
      const keys = (await cache.keys()).filter(key => new URL(key.url).pathname !== skipKey);
      if (!keys.length) return;
      const deadline = Date.now() + RECEIPT_FLUSH_MS;
      // Keep signed payloads in their original queue. Only the last visited
      // path is saved, so a worker restart or deletion of that item is safe.
      const ordered = keys.sort((a,b) => a.url < b.url ? -1 : a.url > b.url ? 1 : 0);
      const settings = await caches.open('bob-push-settings');
      const cursorKey = '/__bob_push_receipt_cursor__';
      const cursor = await settings.match(cursorKey);
      let last = '';
      try { if (cursor) last = await cursor.json(); } catch (_) { /* restart at first key */ }
      const offset = Math.max(0, ordered.findIndex(k => new URL(k.url).pathname > last));
      const batch = ordered.slice(offset).concat(ordered.slice(0,offset)).slice(0,8);
      let visited = '';
      for (const key of batch) {
        if (Date.now() >= deadline) break;
        let saved;
        try { saved = await cache.match(key); } catch (_) { break; }
        if (!saved) continue;
        let raw;
        try { raw = await saved.json(); } catch (_) { await cache.delete(key); continue; }
        const receipt = validReceipt(raw, raw?.receiptState);
        if (!receipt) { await cache.delete(key); continue; }
        const remaining = deadline - Date.now();
        if (remaining <= 0) break;
        visited = new URL(key.url).pathname;
        const outcome = await persistReceipt(receipt, remaining);
        if (outcome === 'retry') break;
        if (outcome === 'stored') await cache.delete(key);
      }
      if (visited && (keys.length > 8 || visited !== new URL(batch[batch.length-1].url).pathname))
        await settings.put(cursorKey,new Response(JSON.stringify(visited)));
      else if (cursor) await settings.delete(cursorKey);
    } catch (_) { /* Missing storage is not a confirmed delivery. */ }
  })();
  receiptFlush = work;
  return work.finally(() => { if (receiptFlush === work) receiptFlush = null; });
}

async function reportPushReceipt(details, receiptState) {
  const receipt = validReceipt(details, receiptState);
  if (!receipt) return;
  let cache = null;
  try {
    cache = await caches.open(RECEIPT_CACHE);
    await cache.put(receiptKey(receipt), new Response(JSON.stringify(receipt)));
    await trimReceiptCache(cache);
  } catch (_) { /* Still try the network without claiming persistence. */ }
  const outcome = await persistReceipt(receipt);
  if (outcome === 'retry') return; // outage/202: no immediate backlog retry
  if (cache) {
    const key = receiptKey(receipt);
    if (outcome === 'stored') {
      try { await cache.delete(key); } catch (_) {}
    }
    // A claim-specific 400 is not a service outage. Keep it unconfirmed,
    // exclude its current attempt and give other claims a bounded turn.
    await flushQueuedReceipts(cache, key);
  }
}

function safeJson(event) {
  try { return event.data ? event.data.json() : {}; }
  catch (_) { return { title: "Bob", body: event.data ? event.data.text() : "Neue Benachrichtigung" }; }
}

// Only bounded, non-sensitive event facts cross the cold-start URL fragment.
// Receipt proofs, raw message bodies and trade identifiers never enter it.
function pushSummary(details) {
  const summary = {};
  if (['early-warning', 'early-warning-withdrawn', 'signal-change', 'market-scenario'].includes(details.eventKind)) summary.eventKind = details.eventKind;
  if (['LONG', 'SHORT'].includes(details.direction)) summary.direction = details.direction;
  for (const key of ['generatedAt', 'signalBarAt', 'dataAt', 'expiresAt']) {
    if (Number.isSafeInteger(details[key]) && details[key] > 0) summary[key] = details[key];
  }
  return summary;
}

// Local, bounded trade-notification receipt view. This never creates a
// server request or proves a native Android display. No price/body/proof
// is stored; exact semantic trade + generation time + event kind only.
const LOCAL_TRADE_RECEIPTS_V2='/__bob_local_trade_receipts_v2__';
const LOCAL_TRADE_KINDS=new Set(['product-giveback','profit-protection','trailing-stop','profit-weak','product-profit-gap','intraday-end','data-unavailable','stop-hit','stop-near','ko-risk-critical','ko-risk-warning','ko-hit','reversal','risk-exit','personal-risk']);
let localTradeReceiptWork=Promise.resolve();
function localTradeReceiptIdentity(details){
  const id=details?.tradeId,at=details?.generatedAt,kind=details?.eventKind;
  if(details?.kind!=='trade'||details.test===true||typeof id!=='string'||!id||id.length>100||
    !Number.isSafeInteger(at)||at<=0||!LOCAL_TRADE_KINDS.has(kind))return null;
  return [id,at,kind];
}
function recordLocalTradeReceipt(identity,state){
  if(!Array.isArray(identity)||identity.length!==3||!['show-resolved','clicked'].includes(state))return Promise.resolve();
  const [id,at,kind]=identity;
  const now=Date.now();
  if(typeof id!=='string'||!id||id.length>100||!Number.isSafeInteger(at)||at<=0||at>now||
      now-at>7*86400000||!LOCAL_TRADE_KINDS.has(kind))return Promise.resolve();
  const key=JSON.stringify(identity);
  const work=localTradeReceiptWork.then(async()=>{
    const cache=await caches.open('bob-push-settings'),old=await cache.match(LOCAL_TRADE_RECEIPTS_V2);
    let rows=old?await old.json():[];
    rows=Array.isArray(rows)?rows.filter(r=>r&&typeof r.key==='string'&&Number.isSafeInteger(r.at)&&r.at<=now&&now-r.at<=7*86400000&&['show-resolved','clicked'].includes(r.state)).slice(-32):[];
    const previous=rows.find(r=>r.key===key);
    if(previous?.state==='clicked'||previous?.state===state)return;
    rows=rows.filter(r=>r.key!==key);
    rows.push({key,at:now,state});
    await cache.put(LOCAL_TRADE_RECEIPTS_V2,new Response(JSON.stringify(rows.slice(-32)),{headers:{'Content-Type':'application/json'}}));
  }).catch(()=>{}); // local evidence is optional; never block normal display
  localTradeReceiptWork=work;return work;
}

self.addEventListener("push", event => {
  const data = safeJson(event);
  const details = data.data || data;
  const localTradeReceipt=localTradeReceiptIdentity(details);
  const title = data.title || "Bob";
  const options = {
    body: data.body || "",
    icon: data.icon || "/icon.svg?v=4",
    badge: data.badge || "/icon.svg?v=4",
    tag: data.tag || "bob",
    renotify: Boolean(data.renotify),
    actions: [{action:"receipt-confirm", title:"Empfang bestätigen"}],
    requireInteraction: Boolean(data.requireInteraction),
    data: { ...pushSummary(details), localTradeReceipt, url: details.url || "/", kind: details.kind || "general", signalId: details.signalId || null, tradeId:details.tradeId||null, riskOnly:details.riskOnly===true, portfolioManaged:details.portfolioManaged===true, portfolioAnchor:details.portfolioManaged===true?details.portfolioAnchor:undefined, expiresAt:details.expiresAt, receiptId:details.receiptId, receiptExpiry:details.receiptExpiry, receiptProof:details.receiptProof }
  };
  event.waitUntil((async()=>{
    if(Number.isFinite(details.expiresAt)&&Date.now()>=details.expiresAt)return;
    if(details.riskOnly===true){
      const cache=await caches.open('bob-push-settings'),response=await cache.match('/__bob_push_preferences__');
      if(!Number.isFinite(details.expiresAt)||!response)return;
      const preferences=await response.json();
      if((details.kind==='general'?(preferences.riskMarket??preferences.risk):preferences.risk)!==true)return;
    }
    if(details.kind==='general'||details.kind==='device-access'){
      // Device-access prompts are opt-in operational notices, not market
      // signals or a command to open an Android app.
      const cache=await caches.open('bob-push-settings'),response=await cache.match('/__bob_push_preferences__');
      if(!(response&&(await response.json()).general===true))return;
    }
    if(details.kind==='trade-closure'){
      const id=details.tradeId;
      if(details.eventKind!=='trade-closed'||typeof id!=='string'||!id||id.length>100||
          !Number.isFinite(details.expiresAt)||!/^bob-trade-closed-[0-9a-f]{32}$/.test(options.tag))return;
      const cache=await caches.open('bob-push-settings');
      const response=await cache.match('/__bob_push_preferences__');
      if(!response||(await response.json()).trade!==true)return;
      const noticeKey='/__bob_trade_completion_seen__/'+encodeURIComponent(id);
      if(await cache.match(noticeKey))return;
      // A terminal notice is not an active-trade warning. Suppress old
      // alerts for this identity without changing any other trade or opt-in.
      await cache.put('/__bob_closed_trade__/'+encodeURIComponent(id),new Response('closed'));
      const notices=await self.registration.getNotifications();
      notices.filter(n=>n.data?.kind==='trade'&&n.data.tradeId===id).forEach(n=>n.close());
      await self.registration.showNotification(title,options);
      await cache.put(noticeKey,new Response('shown'));
      await reportPushReceipt(details,'show-resolved');
      return;
    }
    if(details.kind==='trade'){
      const cache=await caches.open('bob-push-settings');
      const response=await cache.match('/__bob_push_preferences__');
      const prefs=response?await response.json():{};
      if(details.tradeId&&await cache.match('/__bob_closed_trade__/'+encodeURIComponent(details.tradeId)))return;
      if(!prefs.trade)return;
      // Server-journal plans are shared across this private Bob account.
      // Keep the device opt-out and protect a different locally active trade.
      const journal=details.journalManaged===true&&typeof details.tradeId==='string'&&!!details.tradeId;
      // The server may route other exactly identified journal positions to a
      // opted-in device, but only if its currently selected anchor agrees.
      const portfolio=details.portfolioManaged===true&&journal&&details.tradeId.length<=100&&
        /^bob-portfolio-trade-[0-9a-f]{32}$/.test(options.tag)&&Number.isFinite(details.expiresAt)&&
        (prefs.activeTrade?(typeof details.portfolioAnchor==='string'&&details.portfolioAnchor===prefs.tradeId&&details.tradeId!==prefs.tradeId):
          (details.portfolioAnchor===null&&!prefs.tradeId));
      if(details.portfolioManaged===true&&!portfolio)return;
      if(!portfolio&&!details.test&&!journal&&!prefs.activeTrade)return;
      if(!portfolio&&!details.test&&details.tradeId&&details.tradeId!==prefs.tradeId&&(!journal||prefs.activeTrade))return;
    }
    if(String(details.kind||'').startsWith('product-')){
      const cache=await caches.open('bob-push-settings');
      const response=await cache.match('/__bob_push_preferences__');
      const prefs=response?await response.json():{};
      if(prefs.general!==true||!Number.isFinite(details.expiresAt)||Date.now()>=details.expiresAt)return;
    }
    await self.registration.showNotification(title, options);
    await Promise.all([recordLocalTradeReceipt(localTradeReceipt,'show-resolved'),reportPushReceipt(details, 'show-resolved')]);
  })());
});

self.addEventListener("notificationclick", event => {
  // Snapshot the notification metadata BEFORE close() or a browser navigation.
  const details = event.notification.data || {};
  const summary = pushSummary(details);
  const destination = details.kind === 'general' && summary.eventKind
    ? '/#push=' + encodeURIComponent(JSON.stringify(summary)) : details.url || "/";
  let target = "/";
  try {
    const url = new URL(destination, self.location.origin);
    if (url.origin === self.location.origin) target = url.pathname + url.search + url.hash;
  } catch (_) { /* Invalid push destinations fall back to Bob. */ }
  event.notification.close();
  event.waitUntil(Promise.all([
    reportPushReceipt(details, "clicked"),
    recordLocalTradeReceipt(details.localTradeReceipt,'clicked'),
    // A dedicated acknowledgement action should not unexpectedly open Bob;
    // a normal notification tap retains the existing navigation behavior.
    event.action === "receipt-confirm" ? Promise.resolve() :
    clients.matchAll({ type: "window", includeUncontrolled: true }).then(list => {
      // A Zentrale tab does not handle trading messages. Open the actual
      // destination, and navigate existing Bob tabs before focusing them.
      const existing = list.find(client => {
        try {
          const url = new URL(client.url);
          return url.origin === self.location.origin &&
            (url.pathname === "/" || url.pathname === "/Bob.html") &&
            "focus" in client && "navigate" in client;
        } catch (_) { return false; }
      });
      if (existing) {
        return existing.navigate(target).then(client => client ? client.focus() : clients.openWindow(target))
          .catch(() => clients.openWindow(target));
      }
      if (clients.openWindow) return clients.openWindow(target);
    })
  ]));
});

self.addEventListener("message", event => {
  if (event.origin !== self.location.origin) return;
  if (event.data && event.data.type === "BOB_SKIP_WAITING") self.skipWaiting();
  if(event.data?.type==='BOB_PUSH_PREFERENCES')event.waitUntil((async()=>{
    const cache=await caches.open('bob-push-settings');
    const general=event.data.general===true,trade=event.data.trade===true,activeTrade=event.data.activeTrade===true;
    await cache.put('/__bob_push_preferences__',new Response(JSON.stringify({general,trade,activeTrade,risk:event.data.risk===true,riskMarket:(event.data.riskMarket??event.data.risk)===true,tradeId:event.data.tradeId||null})));
    {const notices=await self.registration.getNotifications();notices.filter(n=>n.data?.riskOnly===true&&(n.data.kind==='general'?(event.data.riskMarket??event.data.risk)!==true:event.data.risk!==true)).forEach(n=>n.close());}
    {const notices=await self.registration.getNotifications();notices.filter(n=>{
      const d=n.data;if(d?.kind!=='trade')return false;
      if(!trade)return true;
      if(d.portfolioManaged!==true)return !activeTrade;
      return activeTrade?d.portfolioAnchor!==event.data.tradeId||d.tradeId===event.data.tradeId:
        d.portfolioAnchor!==null||!!event.data.tradeId;
    }).forEach(n=>n.close());}
    if(!trade){const notices=await self.registration.getNotifications();notices.filter(n=>n.data?.kind==='trade-closure').forEach(n=>n.close());}
    if(!general){const notifications=await self.registration.getNotifications({tag:'bob-product-selection'});notifications.forEach(n=>n.close());}
    await flushQueuedReceipts();
  })());
  if(event.data?.type==='BOB_TRADE_CLOSED'&&typeof event.data.tradeId==='string')event.waitUntil((async()=>{
    const cache=await caches.open('bob-push-settings');
    const id=event.data.tradeId;
    await cache.put('/__bob_closed_trade__/'+encodeURIComponent(id),new Response('closed'));
    const notices=await self.registration.getNotifications();
    notices.filter(n=>n.data?.kind==='trade'&&n.data.tradeId===id).forEach(n=>n.close());
  })());
});

// Network-only for the Bob application shell: never let an older service-worker
// cache mask a newly deployed HTML/JS build. API calls are also network-only.
self.addEventListener("fetch", event => {
  if (event.request.method !== "GET") return;
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) return;
  const isApi = url.pathname.startsWith("/api/");
  const isShell = url.pathname === "/" || url.pathname.endsWith("/Bob.html") || url.pathname.endsWith(".js") || url.pathname.endsWith(".css");
  if (!isApi && !isShell) return;
  event.respondWith(fetch(event.request, {cache:"no-store"}).catch(() => {
    if (isApi) {
      return new Response(JSON.stringify({error:"Bob API temporarily unreachable"}), {
        status: 503,
        headers: {"Content-Type":"application/json; charset=utf-8","Cache-Control":"no-store"}
      });
    }
    return new Response("<!doctype html><meta charset=\"utf-8\"><title>Bob wird aktualisiert</title><body style=\"font-family:sans-serif;padding:24px\">Bob wird gerade aktualisiert. Bitte kurz neu laden.</body>", {
      status: 503,
      headers: {"Content-Type":"text/html; charset=utf-8","Cache-Control":"no-store"}
    });
  }));
});

