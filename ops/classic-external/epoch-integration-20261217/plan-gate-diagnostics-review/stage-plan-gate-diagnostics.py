"""Review-only staging against the exact deployed Classic modules.

Adds bounded, fixed diagnostic codes; never changes the original validity
predicate, stored account state, events, entry/exit decisions or scheduler.
Run only on local copies. No provider requests, credentials or deployments.
"""
import argparse
import hashlib
from pathlib import Path

MODEL_SHA = "b7e8105e05b95db8d9cc2c33fb5660df6a57699c7fa11223eb3ef952fecc6eca"
VALIDATOR_SHA = "f03c26103cd33d345c5dbaa5c7ee3658044240d396ef9a5c230c6108e9a390d8"
LEDGER_SHA = "24a6e5fa15511e2f279154cbb8e1d73da4ad455235b5f5c4f26d09201896a0ad"

CLASSIFIER = '''
def _invalid_plan_detail(plan):
    # Called ONLY after the original valid_plan returned False.
    if plan is None:
        return "plan-missing"
    if not isinstance(plan, dict):
        return "plan-type"
    if plan.get("unit") != "USD/oz":
        return "plan-unit"
    if plan.get("kind") not in ("candidate", "active-monitor"):
        return "plan-kind"
    values = [plan.get(k) for k in ("entry", "stop", "target")]
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool)
               and math.isfinite(v) and v > 0 for v in values):
        return "plan-values"
    if plan.get("direction") not in ("LONG", "SHORT"):
        return "plan-direction"
    return "plan-order"
'''

LEDGER_HELPER = '''
// Diagnostic metadata only. Discard absent, malformed or unbound metadata;
 // the original compute admission/commit path remains unchanged.
function safePlanGateDetails(plan, profiles) {
  const details=plan?.planGateDetails;
  if(!details || typeof details!=='object' || Array.isArray(details)) return undefined;
  const allowed=new Set(['plan-missing','plan-type','plan-unit','plan-kind','plan-values','plan-direction','plan-order']);
  const keys=Object.keys(details);
  if(!keys.length || keys.length>profiles.length || keys.some(p=>!profiles.includes(p))) return undefined;
  const out={};
  for(const p of profiles){
    if(!Object.hasOwn(details,p)) continue;
    const a=plan.state?.accounts?.[p];
    if(!allowed.has(details[p]) || a?.reason!=='gate-invalid-plan' ||
       a.status!=='waiting' || a.position!==null ||
       !Array.isArray(plan.events?.[p]) || plan.events[p].length!==0) return undefined;
    out[p]=details[p];
  }
  return out;
}
'''

def read_exact(path, sha):
    b=Path(path).read_bytes()
    if hashlib.sha256(b).hexdigest()!=sha:
        raise ValueError("exact pinned source mismatch: "+str(path))
    return b.decode("utf-8")

def replace_once(text, old, new):
    if text.count(old)!=1:
        raise ValueError("unexpected or already patched source anchor")
    return text.replace(old,new,1)

def patch_model(src):
    old="def process_account(a, market, held_market, terms, rate, now):"
    src=replace_once(src,old,CLASSIFIER+"\n"+old[:-2]+", gate_details=None):")
    anchor='''    if not original.simulation.stop_target_audit.valid_plan(plan):
        a["reason"] = "gate-invalid-plan"
        return events'''
    src=replace_once(src,anchor,'''    if not original.simulation.stop_target_audit.valid_plan(plan):
        a["reason"] = "gate-invalid-plan"
        if gate_details is not None:
            gate_details[a["profile"]] = _invalid_plan_detail(plan)
        return events''')
    src=replace_once(src,'    events = {}\n    for p in original.ACTIVE_PROFILES:', '    events = {}\n    gate_details = {}\n    for p in original.ACTIVE_PROFILES:')
    src=replace_once(src,'events[p] = process_account(a,market,sample["monitoring"].get(p),usable,fx["rate"],now)',
                     'events[p] = process_account(a,market,sample["monitoring"].get(p),usable,fx["rate"],now,gate_details)')
    src=replace_once(src,'"state":state,"events":events,"checked":len(state["accounts"])',
                     '"state":state,"events":events,"planGateDetails":gate_details,"checked":len(state["accounts"])')
    return src

def patch_ledger(src):
    anchor="const payload=JSON.stringify(plan.state),sha=await digest(payload);"
    src=replace_once(src,"function init(storage) {",LEDGER_HELPER+"\nfunction init(storage) {")
    src=replace_once(src,anchor,"const gateDetails=safePlanGateDetails(plan,classicProfiles);\n  "+anchor)
    anchor="eventSha,inputSha,...(continuation.extensions.length?{deadlineExtensions:continuation.extensions}:{})};"
    src=replace_once(src,anchor,"eventSha,inputSha,...(gateDetails?{planGateDetails:gateDetails}:{}),...(continuation.extensions.length?{deadlineExtensions:continuation.extensions}:{})};")
    return src

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--model",required=True)
    ap.add_argument("--validator",required=True)
    ap.add_argument("--ledger",required=True)
    ap.add_argument("--output",required=True)
    args=ap.parse_args()
    model=read_exact(args.model,MODEL_SHA)
    read_exact(args.validator,VALIDATOR_SHA)
    ledger=read_exact(args.ledger,LEDGER_SHA)
    out=Path(args.output)
    out.mkdir(parents=True,exist_ok=False)
    (out/"model_price_plan.py").write_text(patch_model(model),encoding="utf-8")
    (out/"model-price-ledger.mjs").write_text(patch_ledger(ledger),encoding="utf-8")
    print("Pinned, locally staged diagnostic-only model and ledger")
if __name__=="__main__":
    main()
