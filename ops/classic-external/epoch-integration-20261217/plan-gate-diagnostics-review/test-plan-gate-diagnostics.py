"""Differential model tests with synthetic profiles, markets and terms.
The exact deployed model/validator code run; external profile mapper and
market/broker dependencies are isolated stubs, not a live market reproduction.
"""
import copy
import importlib.util
import json
import math
import sys
import types
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m

validator=load("audit","stop_target_audit.py")
profiles=["trend800nov","normal1000nov","ema3000nov","noema5000nov",
          "trend1000dec","normal1000dec","early1000dec","early5m1000nov"]
policy={"daily_loss_fraction":0.15,"exposure_fraction":0.75,"max_holding_minutes":120}
p=types.SimpleNamespace(POLICIES=dict.fromkeys(profiles,policy),entry_block_reason=lambda a,b:None)
sim=types.SimpleNamespace(stop_target_audit=validator,paper_entry_window=lambda n:True,
    finite=lambda x:type(x) in (int,float) and math.isfinite(x),stamp=lambda x:x,
    background_push=types.SimpleNamespace(degiro_session=lambda n:"trading"))
writer=types.ModuleType("bob_classic_isolated_paper_classic_writer")
writer.ACTIVE_PROFILES=profiles; writer.CAPITAL=dict(zip(profiles,[800,1000,3000,5000,1000,1000,1000,1000]));writer.ZONE=ZoneInfo("Europe/Zurich")
writer.profiles=p;writer.simulation=sim;writer.trading_date=lambda d:True
writer.account_market=lambda profile,m,now:dict(m,plan=m["profilePlans"][profile])
sys.modules[writer.__name__]=writer
orig=load("original_model","model_price_plan.py")
new=load("candidate_model","review/model_price_plan.py")
minute=int(datetime(2026,12,18,15,0,tzinfo=writer.ZONE).timestamp()*1000)
now=minute+1000;at=now-100
valid={"kind":"candidate","unit":"USD/oz","entry":1000,"stop":990,"target":1020,"direction":"LONG"}
valid_short={"kind":"candidate","unit":"USD/oz","entry":1000,"stop":1010,"target":980,"direction":"SHORT"}
terms={"XXSYNTHETIC1":{"contractClockVersion":2,"currency":"EUR","underlying":"XAU/USD",
    "checked":at,"direction":"LONG","strike":750,"ko":760,"ratio":0.1,
    "termsBasis":"dated-issuer","termsDate":"2026-12-18","validBefore":None}}
market={"price":1000,"dataAt":at,"ready":True,"priceFresh":True,"session":{"entryAllowed":True},
        "direction":"LONG","atr":5,"analysisBarAt":minute-900000,"ruleVersion":"fixture",
        "learningPolicy":"entry-filter-v2-guarded:baseline","profilePlans":dict.fromkeys(profiles,valid)}
packet={"state":None,"ends":dict.fromkeys(profiles,minute+7200000),"scheduledTime":minute,
        "sample":{"now":now,"classicMarket":market,"spots":{"spot_price_as_of":at,"is_genuine_xauusd_spot":True,
             "estimated":False,"xaus":1000},"classicInputStatus":"policy-confirmed",
             "classicPolicy":{"issuedAt":now-10000,"expiresAt":now+10000,"sourceDigest":"2337776158b70c355fe7093c750988eb34f7f8d0c0a80a92b980254993fc341b"},
             "monitoring":{}},"terms":terms,"fx":{"source":"BiQuote EUR/USD","rate":0.9,"at":at}}
cases=[(None,"plan-missing"),([],"plan-type"),({**valid,"unit":"EUR"},"plan-unit"),
       ({**valid,"kind":"none"},"plan-kind"),({**valid,"entry":True},"plan-values"),
       ({**valid,"stop":float("nan")},"plan-values"),({**valid,"target":0},"plan-values"),
       ({**valid,"direction":"NEUTRAL"},"plan-direction"),({**valid,"stop":1010},"plan-order"),
       ({**valid_short,"target":1100},"plan-order")]
def compare(pkt, expected):
    original=orig.plan_model(copy.deepcopy(pkt)); changed=new.plan_model(copy.deepcopy(pkt))
    details=changed.pop("planGateDetails")
    assert details==expected,(details,expected)
    assert json.dumps(original,sort_keys=True)==json.dumps(changed,sort_keys=True)
    return original
count=0
for plan,code in cases:
    pkt=copy.deepcopy(packet); pkt["sample"]["classicMarket"]["profilePlans"]=dict.fromkeys(profiles,plan)
    result=compare(pkt,dict.fromkeys(profiles,code))
    assert all(not x for x in result["events"].values());count+=1
# Mix profile-specific reasons without broadcasting one generic cause.
pkt=copy.deepcopy(packet)
pkt["sample"]["classicMarket"]["profilePlans"]={**dict(zip(profiles,[c[0] for c in cases[:7]])),profiles[-1]:valid}
mixed=compare(pkt,dict(zip(profiles[:7],[c[1] for c in cases[:7]])))
assert len(mixed["events"][profiles[-1]])==1 and all(not mixed["events"][p] for p in profiles[:-1]);count+=1
# Valid plans still allow all eight modeled entries under the synthetic fixture.
result=compare(packet,{})
assert all(len(e)==1 and e[0]["kind"]=="model-entry" for e in result["events"].values());count+=1
# A real modeled stop exit in a synthetic subsequent minute: unchanged amount, fees, state.
exit_packet=copy.deepcopy(packet);exit_packet["state"]=result["state"];exit_packet["scheduledTime"]+=60000
m=exit_packet["sample"]["classicMarket"]; n=now+60000; t=at+60000
m.update(price=985,dataAt=t,analysisBarAt=minute);exit_packet["sample"]["now"]=n
exit_packet["sample"]["spots"].update(xaus=985,spot_price_as_of=t)
exit_packet["sample"]["classicPolicy"].update(issuedAt=n-10000,expiresAt=n+10000)
exit_packet["fx"]["at"]=t;exit_packet["terms"]["XXSYNTHETIC1"]["checked"]=t
exit_packet["sample"]["monitoring"]={p:copy.deepcopy(m) for p in profiles}
closed=compare(exit_packet,{})
assert all(e[0]["kind"]=="stop" for e in closed["events"].values());count+=1
# Prior entry gate fires before plan validation: no stale reason falsely reported.
pkt=copy.deepcopy(packet);pkt["sample"]["classicMarket"].update(ready=False,profilePlans=dict.fromkeys(profiles,None))
r=compare(pkt,{})
assert all(a["reason"]=="gate-market-not-ready" for a in r["state"]["accounts"].values());count+=1
# An active-monitor plan is valid to the exact validator but not an entry candidate.
pkt=copy.deepcopy(packet);pkt["sample"]["classicMarket"]["profilePlans"]=dict.fromkeys(profiles,{**valid,"kind":"active-monitor"})
r=compare(pkt,{})
assert all(a["reason"]=="gate-plan-not-candidate" for a in r["state"]["accounts"].values());count+=1
print(f"{count}/{count} end-to-end local model differential cases passed")
