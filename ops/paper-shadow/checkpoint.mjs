const limit = 512 * 1024;
const families = new Set(["independent-intraday", "confirmed-scenario"]);
const digest = /^[0-9a-f]{64}$/;
import { WorkerEntrypoint } from "cloudflare:workers";

export default class extends WorkerEntrypoint {
  fetch() { return new Response("Not found", { status: 404 }); }

  // Called by private service binding only, after Render has committed its result.
  async compare(family, snapshot, expectedNextDigest) {
    if (!families.has(family) || typeof snapshot !== "string" ||
        snapshot.length > limit || !digest.test(expectedNextDigest)) {
      throw new Error("invalid comparison");
    }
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
    // Keep the complete numerical representation inside Python. The service
    // binding carries text and the first tick has no saved predecessor field.
    const envelope = checkpoint ? {snapshot, saved:checkpoint.stateJson} : {snapshot};
    let phase = "model-invocation";
    let result;
    try {
      const response = await this.env.MODEL.fetch("https://model.internal/transition", {
        method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(envelope)
      });
      if (!response.ok) {
        const code = await response.text();
        const known = ["predecessor-digest","clock","size","model-input","module","attribute",
                       "runtime","model","envelope"];
        phase = known.includes(code) ? code : "model-http-" + response.status;
        throw new Error("model rejected");
      }
      phase = "model-response";
      result = await response.json();
      phase = "next-digest";
      if (result.nextStateDigest !== expectedNextDigest || result.realOrders !== false)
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
}
async function hash(value) {
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value));
  return Array.from(new Uint8Array(bytes), n => n.toString(16).padStart(2,"0")).join("");
}
