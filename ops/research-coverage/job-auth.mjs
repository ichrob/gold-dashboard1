const AUDIENCE = 'urn:bob:entwickler:jobs';
const ISSUER = "https://token.actions.githubusercontent.com";
const JWK_URL = ISSUER + "/.well-known/jwks";
const REPOSITORY = "ichrob/bob-entwickler";
const WORKFLOW_REF = REPOSITORY + "/.github/workflows/entwicklungsauftrag.yml@refs/heads/main";

function denial(code, status = 403) {
  return new Response(JSON.stringify({ ok: false, error: code }), {
    status, headers: { "content-type": "application/json", "cache-control": "no-store" }
  });
}

function parsePart(value) {
  if (typeof value !== "string" || value.length > 4500 || !/^[A-Za-z0-9_-]+$/.test(value)) {
    throw new Error("bad-token");
  }
  const b64 = value.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(value.length / 4) * 4, "=");
  return JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(b64), (c) => c.charCodeAt(0))));
}

/**
 * Return ONLY a fixed validation stage. Never return token values, headers,
 * payload data, key IDs or private errors. Every non-"ok" stage denies AI.
 */
export async function verifyGithubOIDCDetail(token, getJwks = fetch, now = Date.now(), release = false, audience = AUDIENCE) {
  if (typeof token !== "string" || token.length < 100 || token.length > 12000) return "jwt-size";
  const parts = token.split(".");
  if (parts.length !== 3) return "jwt-shape";
  let phase = "decode";
  try {
    const header = parsePart(parts[0]);
    const payload = parsePart(parts[1]);
    phase = "claims";
    const timestamp = Math.floor(now / 1000);
    if (header.alg !== "RS256" || typeof header.kid !== "string" || header.kid.length > 160) return "jwt-header";
    if (payload.iss !== ISSUER) return "claim-issuer";
    if (payload.aud !== audience) return "claim-audience";
    if (payload.repository_id !== "1476920162" || payload.repository !== REPOSITORY || payload.repository_owner !== "ichrob") return "claim-repository";
    if (payload.ref !== "refs/heads/main") return "claim-ref";
    const expectedWorkflow = release ? REPOSITORY + "/.github/workflows/bob-entwickler-android.yml@refs/heads/main" : WORKFLOW_REF;
    if (release && !["push","workflow_dispatch"].includes(payload.event_name)) return "claim-event";
    if (payload.workflow_ref !== expectedWorkflow) return "claim-workflow";
    if (!["push","schedule","workflow_dispatch"].includes(payload.event_name)) return "claim-event";
    if (!Number.isInteger(payload.iat) || !Number.isInteger(payload.exp)
        || payload.iat > timestamp + 60 || payload.iat < timestamp - 300
        || payload.exp <= timestamp || payload.exp > timestamp + 600) return "claim-clock";
    // Fixed issuer URL; never read JWKS location from untrusted JWT fields.
    phase = "jwks-fetch";
    // Workers implements only 'follow' and 'manual'. 'error' throws before I/O.
    // 'manual' does not follow redirects; all 3xx responses fail the !ok gate.
    const keysResponse = await getJwks(JWK_URL, { redirect: "manual" });
    if (!keysResponse.ok) return "jwks-http";
    phase = "jwks-parse";
    const keys = await keysResponse.json();
    if (!Array.isArray(keys.keys) || keys.keys.length > 20) return "jwks-shape";
    const jwk = keys.keys.find(k => k.kid === header.kid && k.kty === "RSA" && k.use === "sig");
    if (!jwk || jwk.alg && jwk.alg !== "RS256") return "jwks-kid";
    phase = "jwk-import";
    const key = await crypto.subtle.importKey("jwk", jwk, { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["verify"]);
    phase = "signature-decode";
    const signaturePart = parts[2];
    if (!/^[A-Za-z0-9_-]+$/.test(signaturePart)) return "jwt-signature-shape";
    const signature = Uint8Array.from(atob(signaturePart.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(signaturePart.length / 4) * 4, "=")), c => c.charCodeAt(0));
    const data = new TextEncoder().encode(parts[0] + "." + parts[1]);
    phase = "signature-verify";
    return await crypto.subtle.verify("RSASSA-PKCS1-v1_5", key, signature, data) ? "ok" : "signature-invalid";
  } catch (_) {
    // Never expose exception text, JWT data, key IDs, URLs or headers.
    return "exception-" + phase;
  }
}

// Backwards-compatible boolean API for the offline negative-case tests.
export async function verifyGithubOIDC(token, getJwks = fetch, now = Date.now(), release = false) {
  return await verifyGithubOIDCDetail(token, getJwks, now) === "ok";
}
