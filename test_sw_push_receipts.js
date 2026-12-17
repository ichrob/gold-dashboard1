"use strict";
// Standalone service-worker regression: real click only, durable retry after
// HTTP 503/202, distinct show/click claims, no synthetic handset receipt.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

class FakeResponse {
  constructor(text) { this.body = text; }
  async json() { return JSON.parse(this.body); }
}
class FakeCache {
  constructor() { this.items = new Map(); }
  toKey(key) { return typeof key === "string" ? key : new URL(key.url).pathname; }
  async put(key, response) { this.items.set(this.toKey(key), response); }
  async match(key) { return this.items.get(this.toKey(key)); }
  async keys() { return [...this.items.keys()].map(key => ({url:"https://bob.example"+key})); }
  async delete(key) { return this.items.delete(this.toKey(key)); }
}
async function main() {
  const listeners = {}, cachesMap = new Map(), requests = [], notifications = [];
  const timeouts = [];
  const baseTime = Date.now();
  let elapsed = 0;
  class ReceiptClock extends Date {
    static now() { return baseTime + elapsed; }
  }
  let rejectPrefix = false;
  let status = 503, beforeReceipt, hang = false, rejectedId = null;
  const caches = {
    async open(name) {
      if (!cachesMap.has(name)) cachesMap.set(name, new FakeCache());
      return cachesMap.get(name);
    },
    async keys() { return [...cachesMap.keys()]; },
    async delete(name) { return cachesMap.delete(name); }
  };
  const self = {
    location: {origin:"https://bob.example"},
    addEventListener(name, handler) { listeners[name] = handler; },
    skipWaiting() {},
    clients: {claim: async () => {}},
    registration: {
      async showNotification(title, options) {notifications.push({title, options});},
      async getNotifications() { return []; }
    }
  };
  const clients = {
    async matchAll() { return []; },
    async openWindow() {}
  };
  const fetch = async (path, opts) => {
    assert.equal(path, "/api/push/device-receipt");
    assert.equal(opts.credentials, "omit");
    assert.equal(opts.method, "POST");
    const body = JSON.parse(opts.body);
    assert.equal(Object.keys(body).sort().join(","),
                 "receiptExpiry,receiptId,receiptProof,receiptState");
    requests.push(body);
    if (hang) return new Promise((resolve, reject) => {
      assert(opts.signal, "Stalled receipt needs a cancellable request");
      if (opts.signal.aborted) reject(new Error("aborted"));
      else opts.signal.addEventListener("abort", () => reject(new Error("aborted")), {once:true});
    });
    if (beforeReceipt) await beforeReceipt();
    const code = body.receiptId === rejectedId || (rejectPrefix && body.receiptId.startsWith("0")) ? 400 : status;
    return {status:code, json:async () => ({stored:code===200})};
  };
  const boot = () => vm.runInNewContext(fs.readFileSync("sw.js","utf8"), {
    self, clients, caches, fetch, Response:FakeResponse,
    URL, Date:ReceiptClock, Promise, Number, String, JSON, Boolean, console,
    AbortController, clearTimeout, setTimeout: (fn, ms) => {
      assert(ms > 0 && ms <= 8000);
      timeouts.push(ms);
      return setTimeout(fn, hang ? 0 : ms);
    }
  }, {filename:"sw.js"});
  boot();
  assert.equal(typeof listeners.push, "function");
  assert.equal(typeof listeners.notificationclick, "function");
  const settings = await caches.open("bob-push-settings");
  await settings.put("/__bob_push_preferences__", new FakeResponse('{"general":true,"trade":false}'));
  const proof = {receiptId:"a".repeat(32),receiptProof:"b".repeat(64),
                 receiptExpiry:Math.floor(Date.now()/1000)+86400, kind:"general"};
  let pushWait;
  listeners.push({
    data:{json:()=>({title:"Bob",body:"Test message in mock only",data:proof})},
    waitUntil(promise){pushWait=promise;}
  });
  await pushWait;
  assert.equal(notifications.length,1);
  assert.equal(notifications[0].options.actions[0].action, "receipt-confirm");
  assert.equal(requests.length, 1, "503 must not immediately send the same receipt twice");
  assert(requests.every(r=>r.receiptState==="show-resolved"),
    "Browser show must never fabricate a click");
  const queue = await caches.open("bob-push-receipt-queue-v1");
  assert.equal((await queue.keys()).length,1, "503 keeps show receipt for retry");

  let clickWait, closed=false, opened=false;
  const notification = {
    data: {...proof},
    close() {closed=true; this.data=null;}
  };
  listeners.notificationclick({
    action:"receipt-confirm", notification,
    waitUntil(promise){clickWait=promise;}
  });
  await clickWait;
  assert(closed);
  assert.equal((await queue.keys()).length,2, "503 keeps actual click receipt");
  assert.equal(requests.length, 2, "failed click must not retry an entire outage backlog");
  assert(requests.some(r=>r.receiptState==="clicked"));
  assert(!opened, "Acknowledgement action must not navigate");

  // A slow retry must not delay a newly requested opt-out.
  let settingsAtRetry;
  beforeReceipt = async () => {
    settingsAtRetry = await (await settings.match("/__bob_push_preferences__")).json();
  };
  let preferenceWait;
  listeners.message({origin:self.location.origin,data:{type:"BOB_PUSH_PREFERENCES",general:false},
    waitUntil(promise){preferenceWait=promise;}});
  await preferenceWait;
  assert.equal(settingsAtRetry.general, false);
  beforeReceipt = null;
  await settings.put("/__bob_push_preferences__", new FakeResponse('{"general":true,"trade":false}'));

  status=202;
  let activateWait;
  listeners.activate({waitUntil(p){activateWait=p;}});
  await activateWait;
  assert.equal((await queue.keys()).length,2, "Old 202 queued response is not durable");
  status=200;
  listeners.activate({waitUntil(p){activateWait=p;}});
  await activateWait;
  assert.equal((await queue.keys()).length,0, "200 + stored:true clears queue");
  assert(requests.some(r=>r.receiptState==="show-resolved"));
  assert(requests.some(r=>r.receiptState==="clicked"));

  // A stalled connection is bounded and keeps the current signed receipt.
  const stalled = {...proof, receiptId:"c".repeat(32)};
  const stalledBefore = requests.length;
  hang = true;
  listeners.push({data:{json:()=>({title:"Bob",data:stalled})},waitUntil(p){pushWait=p;}});
  await pushWait;
  assert.equal(requests.length, stalledBefore+1, "no duplicate during hung connection");
  assert.equal((await queue.keys()).length,1, "timeout keeps original signed receipt");
  hang = false;
  listeners.activate({waitUntil(p){activateWait=p;}});
  await activateWait;
  assert.equal((await queue.keys()).length,0, "next natural event retries timed-out receipt");

  // A newly rejected claim must not block older valid receipts, and
  // must not be attempted a second time during its own push wake.
  const oldClaim = {receiptId:"1".repeat(32),receiptProof:proof.receiptProof,
    receiptExpiry:proof.receiptExpiry,receiptState:"show-resolved"};
  await queue.put("/__bob_pending_push_receipt__/"+oldClaim.receiptId+"/show-resolved",
    new FakeResponse(JSON.stringify(oldClaim)));
  const newRejected = {...proof,receiptId:"2".repeat(32)};
  rejectedId = newRejected.receiptId;
  const directBefore = requests.length;
  listeners.push({data:{json:()=>({title:"Bob",data:newRejected})},waitUntil(p){pushWait=p;}});
  await pushWait;
  assert.deepEqual(requests.slice(directBefore).map(r=>r.receiptId),
    [newRejected.receiptId, oldClaim.receiptId],
    "direct 400 must neither starve the older claim nor immediately retry itself");
  assert.equal((await queue.keys()).length,1);
  assert(await queue.match("/__bob_pending_push_receipt__/"+newRejected.receiptId+"/show-resolved"));
  rejectedId = null;
  listeners.activate({waitUntil(p){activateWait=p;}});
  await activateWait;
  assert.equal((await queue.keys()).length,0);

  // Two existing wake events share one bounded flush. A rejected old
  // proof stays unconfirmed but must not prevent a later valid receipt.
  const rejected = {...proof, receiptId:"d".repeat(32), receiptState:"show-resolved"};
  const later = {...proof, receiptId:"e".repeat(32), receiptState:"show-resolved"};
  for (const claim of [rejected, later]) {
    const {kind, ...payload}=claim;
    await queue.put("/__bob_pending_push_receipt__/"+payload.receiptId+"/show-resolved",
      new FakeResponse(JSON.stringify(payload)));
  }
  rejectedId = rejected.receiptId;
  const beforePair = requests.length;
  let one, two;
  listeners.activate({waitUntil(p){one=p;}});
  listeners.activate({waitUntil(p){two=p;}});
  await Promise.all([one,two]);
  assert.equal(requests.length,beforePair+2,"one flush for concurrent activation");
  assert.equal((await queue.keys()).length,1,"rejected is unconfirmed; later receipt stored");
  rejectedId = null;
  listeners.activate({waitUntil(p){activateWait=p;}});
  await activateWait;
  assert.equal((await queue.keys()).length,0);

  // Bound each natural wake even across worker restarts. Eight permanent
  // rejections cannot monopolize the queue while a ninth receipt is valid.
  rejectPrefix = true;
  const ids = Array.from({length:8}, (_,i)=>"0".repeat(31)+i).concat("f".repeat(32));
  for (const id of ids) {
    const claim = {receiptId:id, receiptExpiry:proof.receiptExpiry,
      receiptProof:proof.receiptProof, receiptState:"show-resolved"};
    await queue.put("/__bob_pending_push_receipt__/"+id+"/show-resolved",
      new FakeResponse(JSON.stringify(claim)));
  }
  const start = requests.length;
  for (let i=0;i<2;i++) {
    boot();
    const before = requests.length;
    listeners.activate({waitUntil(p){activateWait=p;}});
    await activateWait;
    assert(requests.length - before <= 8);
  }
  assert(requests.slice(start).some(r=>r.receiptId===ids[8]), "ninth receipt must get a turn");
  assert.equal((await queue.keys()).length,8);
  rejectPrefix=false;
  listeners.activate({waitUntil(p){activateWait=p;}});
  await activateWait;

  // A slow durable reply may use more than the old five-second request
  // allowance. The remaining backlog time still ends at the same wake limit.
  const pendingClaim = {receiptId:"e".repeat(32), receiptExpiry:proof.receiptExpiry,
    receiptProof:proof.receiptProof, receiptState:"show-resolved"};
  await queue.put("/__bob_pending_push_receipt__/"+pendingClaim.receiptId+"/show-resolved",
    new FakeResponse(JSON.stringify(pendingClaim)));
  beforeReceipt = async () => {
    if (requests.at(-1).receiptId === proof.receiptId) elapsed += 7000;
  };
  const timerStart = timeouts.length;
  listeners.push({data:{json:()=>({data:proof})},waitUntil(p){pushWait=p;}});
  await pushWait;
  assert.deepEqual(timeouts.slice(timerStart), [8000, 6000]);
  assert.equal((await queue.keys()).length, 0);
  beforeReceipt = null;

  // Expired proof cannot be retroactively turned into a receipt.
  const prev=requests.length;
  let staleWait;
  listeners.notificationclick({
    action:"receipt-confirm",
    notification:{data:{...proof,receiptExpiry:1},close(){}},
    waitUntil(p){staleWait=p;}
  });
  await staleWait;
  assert.equal(requests.length,prev);
  // Cold start carries event facts, never signed receipt credentials.
  const facts={...proof,eventKind:'early-warning',direction:'SHORT',generatedAt:Date.now(),signalBarAt:Date.now()-1000,expiresAt:Date.now()+180000};
  listeners.push({data:{json:()=>({title:'FRÜHWARNUNG · SHORT',data:facts})},waitUntil(p){pushWait=p;}});
  await pushWait;
  const saved=notifications.at(-1).options.data;
  assert.equal(saved.eventKind,'early-warning');
  assert.equal(saved.direction,'SHORT');
  let target;
  clients.openWindow=async url=>{target=url;};
  listeners.notificationclick({notification:{data:saved,close(){}},waitUntil(p){clickWait=p;}});
  await clickWait;
  assert(target.startsWith('/#push='));
  const decoded=JSON.parse(decodeURIComponent(target.split('#push=')[1]));
  assert.equal(decoded.eventKind,'early-warning');
  assert.equal(decoded.generatedAt,facts.generatedAt);
  assert(!target.includes('receipt'));
  // Existing Bob window receives the same metadata and is focused.
  let navigated,focused=false;
  clients.matchAll=async()=>[{url:"https://bob.example/",async navigate(value){navigated=value;return this;},async focus(){focused=true;}}];
  listeners.notificationclick({notification:{data:saved,close(){}},waitUntil(p){clickWait=p;}});
  await clickWait;
  assert.equal(JSON.parse(decodeURIComponent(navigated.split('#push=')[1])).direction,'SHORT');assert(focused);
  console.log("push worker receipts: durable show/click retries, privacy, expiry OK");
}
main().catch(error => {console.error(error);process.exitCode=1;});
