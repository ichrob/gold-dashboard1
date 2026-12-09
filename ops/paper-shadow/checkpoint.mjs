const limit = 512 * 1024;
const families = new Set(["independent-intraday", "confirmed-scenario"]);
const digest = /^[0-9a-f]{64}$/;
import { WorkerEntrypoint } from "cloudflare:workers";

const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
function modelCompute(env, version) {
  const ns = env.SHADOW_MODEL_COMPUTE;
  if (typeof version !== "string" || !uuid.test(version) ||
      typeof ns?.idFromName !== "function" || typeof ns?.get !== "function")
    throw new Error("private shadow compute unavailable");
  return {stub:ns.get(ns.idFromName("shadow-model-compute-v1")), version};
}
function callModel(model, envelope) {
  // Never use the potentially over-budget normal Python HTTP Worker.
  return model.stub.fetch("https://model.internal/transition", {
    method:"POST", redirect:"manual",
    headers:{"Content-Type":"application/json", "X-Bob-Model-Version":model.version},
    body:JSON.stringify(envelope)
  });
}
function modelResponseBound(response, model) {
  return response.headers.get("X-Bob-Model-Version") === model.version &&
    response.headers.get("X-Bob-Shadow-Compute") === "sqlite-do-v1";
}

export default class extends WorkerEntrypoint {
  fetch() { return new Response("Not found", { status: 404 }); }

  // Called by private service binding only, after Render has committed its result.
  async compare(family, snapshot, expectedNextDigest) {
    if (!families.has(family) || typeof snapshot !== "string" ||
        snapshot.length > limit || !digest.test(expectedNextDigest)) {
      throw new Error("invalid comparison");
    }
    // Optional, explicit diagnostic epoch. An invalid or expired configuration
    // fails closed, never falls through to the original comparison chain.
    if (this.env.PAPER_CPU_COMPARE_EPOCH !== undefined)
      return this.#compareCpuEpoch(family, snapshot, expectedNextDigest);
    const input = JSON.parse(snapshot);
    const expectedVersion = family === "confirmed-scenario" ? "confirmed-scenario-shadow-v1" : "independent-intraday-paper-20261123-v1";
    if (input.state?.version !== expectedVersion) throw new Error("wrong family");
    const key = "simulation-shadow/v1/" + family + ".json";
    const previous = await this.env.CHECKPOINTS.get(key);
    let checkpoint;
    if (previous) {
      checkpoint = await previous.json();
      if (checkpoint.checkedAt === input.now && checkpoint.nextDigest === expectedNextDigest &&
          checkpoint.snapshotHash === await hash(snapshot)) return {status:"replayed"};
      if (checkpoint.nextDigest !== input.expectedStateDigest) throw new Error("checkpoint gap");
      // Python verifies the saved predecessor using canonical Python JSON.
    }
    // Keep the complete numerical representation inside Python. The private
    // DO carries text; the first tick has no saved predecessor field. A missing
    // direct binding/pin blocks before a new diagnosis or checkpoint write.
    const envelope = checkpoint ? {snapshot, saved:checkpoint.stateJson} : {snapshot};
    const model = modelCompute(this.env,this.env.SHADOW_MODEL_VERSION);
    let phase = "model-invocation";
    let result;
    try {
      const response = await callModel(model,envelope);
      if (!response.ok) {
        const code = await response.text();
        const known = ["predecessor-digest","clock","size","model-input","module","attribute",
                       "runtime","model","envelope"];
        phase = known.includes(code) ? code : "model-http-" + response.status;
        throw new Error("model rejected");
      }
      phase = "model-version";
      if (!modelResponseBound(response,model)) throw new Error("model version mismatch");
      phase = "model-response";
      result = await response.json();
      phase = "next-digest";
      if (result.nextStateDigest !== expectedNextDigest || result.realOrders !== false ||
          typeof result.stateJson !== "string" || result.stateJson.length > limit ||
          await hash(result.stateJson) !== expectedNextDigest)
        throw new Error("simulation mismatch");
    } catch {
      // Two fixed private receipts. No prices, input snapshots or accounts.
      await this.env.CHECKPOINTS.put("simulation-shadow/diagnosis/" + family + ".json",
        JSON.stringify({family, checkedAt:input.now, phase}));
      throw new Error("comparison failed");
    }
    const body = JSON.stringify({stateJson:result.stateJson, checkedAt:input.now,
      nextDigest:result.nextStateDigest, snapshotHash:await hash(snapshot)});
    const written = await this.env.CHECKPOINTS.put(key, body, {
      onlyIf: previous ? {etagMatches:previous.etag} : {etagDoesNotMatch:"*"}
    });
    if (!written) throw new Error("concurrent update");
    return {status:"matched", checkedAt:input.now, nextDigest:result.nextStateDigest};
  }
  // This fixed namespace is a comparison only, not a ledger or a reset of v1.
  // The trusted gateway is unchanged: only its authenticated post-commit feed
  // can call compare. No caller-selected epoch or unbounded new object keys.
  async #compareCpuEpoch(family, snapshot, expectedNextDigest) {
    const epoch = "cpu-2386-v1";
    const revision = "4e31498ff8c01aebe7ec49e26bba6d8c6f6d0fad";
    // GitHub merge commit #2386, 2026-12-01T20:21:26Z.
    const revisionIntegratedAt = 1796156486000;
    const config = JSON.parse(this.env.PAPER_CPU_COMPARE_EPOCH);
    const wall = Date.now();
    const validClock = t => Number.isSafeInteger(t) && t > 0;
    if (!config || config.epoch !== epoch || config.revision !== revision ||
        typeof config.modelVersionId !== "string" || !uuid.test(config.modelVersionId) ||
        !validClock(config.issuedAt) || !validClock(config.expiresAt) ||
        config.issuedAt < revisionIntegratedAt || config.issuedAt > wall || wall >= config.expiresAt ||
        config.expiresAt - config.issuedAt > 900000 ||
        !config.anchors || Object.keys(config.anchors).length !== families.size ||
        [...families].some(f => !validClock(config.anchors[f]?.checkedAt) ||
          !digest.test(config.anchors[f]?.nextDigest || "")))
      throw new Error("invalid comparison epoch");

    const anchor = config.anchors[family];
    const input = JSON.parse(snapshot);
    const version = family === "confirmed-scenario" ? "confirmed-scenario-shadow-v1" :
        "independent-intraday-paper-20261123-v1";
    const predecessorAt = input.state?.checkedAt;
    if (input.state?.version !== version ||
        !digest.test(input.expectedStateDigest || "") ||
        !validClock(predecessorAt) || !validClock(input.now) ||
        predecessorAt >= input.now || input.now < config.issuedAt ||
        input.now > wall || input.now >= config.expiresAt || predecessorAt <= anchor.checkedAt)
      throw new Error("invalid epoch observation");

    // Pin the preserved legacy evidence. Do not overwrite it or interpret the
    // intervening, unobserved interval as a successful replay.
    const legacy = await this.env.CHECKPOINTS.get("simulation-shadow/v1/" + family + ".json");
    const prior = legacy && await legacy.json();
    if (!prior || prior.checkedAt !== anchor.checkedAt ||
        prior.nextDigest !== anchor.nextDigest ||
        typeof prior.stateJson !== "string" ||
        await hash(prior.stateJson) !== anchor.nextDigest)
      throw new Error("legacy anchor mismatch");

    const key = "simulation-shadow/comparison/" + epoch + "/" + family + ".json";
    const previous = await this.env.CHECKPOINTS.get(key);
    const cp = previous && await previous.json();
    const snapshotHash = await hash(snapshot);
    if (cp) {
      if (cp.epoch !== epoch || cp.revision !== revision ||
          cp.modelVersionId !== config.modelVersionId ||
          cp.legacyDigest !== anchor.nextDigest || cp.legacyCheckedAt !== anchor.checkedAt ||
          !validClock(cp.seedCheckedAt) || !digest.test(cp.seedDigest || "") ||
          !validClock(cp.checkedAt) || ![1,2].includes(cp.matched) ||
          typeof cp.stateJson !== "string" || await hash(cp.stateJson) !== cp.nextDigest)
        throw new Error("epoch checkpoint integrity");
      if (cp.checkedAt === input.now && cp.nextDigest === expectedNextDigest &&
          cp.snapshotHash === snapshotHash) return {status:"replayed"};
      if (cp.matched >= 2) throw new Error("epoch budget exhausted");
      if (cp.checkedAt !== predecessorAt || cp.nextDigest !== input.expectedStateDigest)
        throw new Error("epoch checkpoint gap");
    } else if (input.expectedStateDigest === anchor.nextDigest) {
      throw new Error("epoch requires newer committed predecessor");
    }
    // On the first comparison Python validates the complete authenticated
    // Render predecessor's canonical digest; subsequently it validates saved.
    // A later checkpoint can never seed another epoch at this fixed key.
    // Reserve the expensive invocation BEFORE calling Python. Result CAS
    // alone protects the ledger but cannot bound concurrent or failed CPU
    // attempts across sender processes/restarts. Four fixed receipt keys
    // maximum for this epoch; never release a claim after ambiguous failure.
    // Binding and pin must exist before burning a single-invocation claim.
    const model = modelCompute(this.env,config.modelVersionId);
    const slot = cp ? cp.matched + 1 : 1;
    const claimKey = "simulation-shadow/comparison/" + epoch + "/claims/" +
      family + "-" + slot + ".json";
    if (Date.now() >= config.expiresAt) throw new Error("epoch expired");
    const claim = await this.env.CHECKPOINTS.put(claimKey, JSON.stringify({
      epoch, revision, modelVersionId:config.modelVersionId, family, slot, predecessorAt,
      predecessorDigest:input.expectedStateDigest, snapshotHash,
      comparisonOnly:true, realOrders:false
    }), {onlyIf:new Headers({"If-None-Match":"*"})});
    if (!claim) throw new Error("epoch invocation already reserved");
    // Expiry or interruption after reservation burns this slot. Never retry
    // an uncertain invocation; keep earlier matched evidence intact.
    if (Date.now() >= config.expiresAt) throw new Error("epoch expired");
    const envelope = cp ? {snapshot, saved:cp.stateJson} : {snapshot};
    const response = await callModel(model,envelope);
    if (!response.ok) throw new Error("epoch model rejected");
    if (!modelResponseBound(response,model))
      throw new Error("epoch model version mismatch");
    const result = await response.json();
    if (result.realOrders !== false || result.nextStateDigest !== expectedNextDigest ||
        typeof result.stateJson !== "string" || result.stateJson.length > limit ||
        await hash(result.stateJson) !== expectedNextDigest)
      throw new Error("epoch result mismatch");
    const state = JSON.parse(result.stateJson);
    if (state.version !== version || state.checkedAt !== input.now)
      throw new Error("epoch result clock");
    // One durable CAS writer per family for this diagnostic key. Never publish
    // an authoritative ledger. Preserve the seed and gap metadata on all writes.
    if (Date.now() >= config.expiresAt) throw new Error("epoch expired");
    const body = JSON.stringify({epoch, revision, modelVersionId:config.modelVersionId, comparisonOnly:true,
      measurementGap:true, realOrders:false, legacyDigest:anchor.nextDigest,
      legacyCheckedAt:anchor.checkedAt, seedDigest:cp ? cp.seedDigest : input.expectedStateDigest,
      seedCheckedAt:cp ? cp.seedCheckedAt : predecessorAt, matched:cp ? cp.matched+1 : 1,
      stateJson:result.stateJson, checkedAt:input.now, nextDigest:expectedNextDigest, snapshotHash});
    const written = await this.env.CHECKPOINTS.put(key, body, {
      onlyIf: previous ? {etagMatches:previous.etag} : {etagDoesNotMatch:"*"}
    });
    if (!written) throw new Error("concurrent epoch update");
    return {status:"matched", checkedAt:input.now, nextDigest:expectedNextDigest};
  }
}
async function hash(value) {
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value));
  return Array.from(new Uint8Array(bytes), n => n.toString(16).padStart(2,"0")).join("");
}
