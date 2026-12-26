# Classic isolated epoch — compute-side review (not deployed)

Owner request #2310/7821011373: start separate model campaigns at original capital and preserve historical results. This review is the isolated Python compute half only. Actual source extracted read-only from the active bob-classic-model Worker on 17 Dec. Source SHA256 (normalized extracted bytes): b7e8105e05b95db8d9cc2c33fb5660df6a57699c7fa11223eb3ef952fecc6eca. Candidate SHA256: 712515d1e62d98b10fccd14f2fa6cb43fc47f2f7215dccaa993e570c4d1d54d8.

Suggested next identity is `classic-model-price-20261218-epoch2` (draft only, no activation time). Existing packet shape and campaign remain accepted; a new packet must request the exact allowlisted new identity; old/new state mismatch and replays fail. First new tick commits flat genesis only after original market/FX/terms gates pass, next tick uses the existing strategy. Trade case hashes include campaign. No modifications to risk/DEGIRO/market inputs. Existing book remains isolated and its open positions are not closed artificially.

**Integration needed:** Ledger JavaScript hardcodes original identity at routing, state validation, rolling continuation and receipt; it must accept a pinned epoch, pass its campaign to model compute, check the response and state campaign, use a separate DO ledger, and prevent old/new routing overlap. Model version binding is pinned; coordinate deploy with backwards-compatible compute first, then route only after prior writer quiescence, cost/admission and actual original input proof. Preserve provider terms refresh limits across transition or start next regular day. Genesis, restart/CAS/duplicate, actual buy/sell/fees/FX/KO and natural receipts remain mandatory. No extra cron or R2/Render load. No live change or deployment.

11/11 local unit checks passed on exact original and modified plan logic with synthetic dependencies and stubbed account strategy; not full trade simulation or production proof.

## Compute patch

```diff
--- model_price_plan_original.py
+++ model_price_plan_candidate.py
@@ -10,6 +10,13 @@
 import bob_classic_isolated_paper_classic_writer as original
 
 CAMPAIGN = "classic-model-price-20261210"
+NEXT_CAMPAIGN = "classic-model-price-20261218-epoch2"  # draft, not activated
+
+def campaign_identity(packet):
+    value = packet.get("campaign", CAMPAIGN)
+    if type(value) is not str or value not in (CAMPAIGN, NEXT_CAMPAIGN):
+        raise ValueError("campaign identity")
+    return value
 CAPITAL = dict.fromkeys(original.ACTIVE_PROFILES, 1000) | original.CAPITAL
 VERSION = "intrinsic-paper-v1"
 HALF_SPREAD = .005  # assumed, not issuer spread
@@ -50,10 +57,12 @@
             and (t["ko"] >= t["strike"] if t["direction"] == "LONG" else t["ko"] <= t["strike"]))
 
 
-def initialize(start, ends):
+def initialize(start, ends, campaign=CAMPAIGN):
+    if campaign not in (CAMPAIGN, NEXT_CAMPAIGN):
+        raise ValueError("campaign identity")
     if set(ends) != set(CAPITAL) or any(type(v) is not int or v <= start for v in ends.values()):
         raise ValueError("campaign deadlines")
-    return {"campaign": CAMPAIGN, "version": VERSION, "startAt": start, "lastMinute": None,
+    return {"campaign": campaign, "version": VERSION, "startAt": start, "lastMinute": None,
             "modelOnly": True, "realOrders": False, "costAssumptions":{"halfSpread":HALF_SPREAD,"slippagePerSide":SLIPPAGE,"feePerOrderEur":FEE},"accounts": {
                 p: {"profile": p, "initialCapital": c, "cash": c, "equity": c, "realized": 0.,
                     "fees": 0., "entries": 0, "exits": 0, "unknown": 0, "position": None,
@@ -93,7 +102,7 @@
     a["equity"] = None
 
 
-def process_account(a, market, held_market, terms, rate, now):
+def process_account(a, market, held_market, terms, rate, now, campaign=CAMPAIGN):
     policy = original.profiles.POLICIES[a["profile"]]
     gold = market["price"]
     at = market["dataAt"]
@@ -272,7 +281,7 @@
     if end <= now:
         raise ValueError("insufficient contract holding window")
     import hashlib, json
-    ident = hashlib.sha256(json.dumps([CAMPAIGN,a["profile"],key,isin],sort_keys=True).encode()).hexdigest()
+    ident = hashlib.sha256(json.dumps([campaign,a["profile"],key,isin],sort_keys=True).encode()).hexdigest()
     trade = {"tradeId": ident, "dir": m["direction"], "entry": plan["entry"], "stop": plan["stop"],
              "target": plan["target"], "initialRisk": abs(plan["entry"]-plan["stop"]),
              "instrument": "XAU/USD", "active": True, "product": None}
@@ -288,8 +297,10 @@
 
 
 def plan_model(packet):
-    if set(packet) != {"state","ends","scheduledTime","sample","terms","fx"}:
+    required = {"state","ends","scheduledTime","sample","terms","fx"}
+    if set(packet) not in (required, required | {"campaign"}):
         raise ValueError("model packet shape")
+    campaign = campaign_identity(packet)
     sample, now, minute = packet["sample"],packet["sample"]["now"],packet["scheduledTime"]
     market = sample["classicMarket"]
     fx = packet["fx"]
@@ -314,19 +325,26 @@
     usable = {k:v for k,v in terms.items() if valid_terms(v,now)}
     if not usable:
         raise ValueError("no verified current model terms")
-    state = copy.deepcopy(packet["state"]) if packet["state"] is not None else initialize(now,packet["ends"])
-    if (state.get("campaign") != CAMPAIGN or state.get("version")!=VERSION or state.get("modelOnly") is not True
+    state = copy.deepcopy(packet["state"]) if packet["state"] is not None else initialize(now,packet["ends"],campaign)
+    if (state.get("campaign") != campaign or state.get("version")!=VERSION or state.get("modelOnly") is not True
         or state.get("realOrders") is not False or set(state["accounts"]) != set(CAPITAL)
         or (state["lastMinute"] is not None and state["lastMinute"]>=minute)):
         raise ValueError("state identity")
     events = {}
+    genesis = packet["state"] is None and campaign == NEXT_CAMPAIGN
     for p in original.ACTIVE_PROFILES:
         a=state["accounts"][p]
         if a["profile"]!=p or a["initialCapital"]!=CAPITAL[p] or a["endAt"]!=packet["ends"][p]:
             raise ValueError("account identity")
-        events[p] = process_account(a,market,sample["monitoring"].get(p),usable,fx["rate"],now)
+        # First new-epoch receipt is deliberately flat, so starting balance is
+        # independently verifiable before any modeled order. Subsequent ticks
+        # call the unchanged original strategy and all original input gates.
+        events[p] = [] if genesis else process_account(a,market,sample["monitoring"].get(p),usable,fx["rate"],now,campaign)
+        if genesis:
+            a["checkedAt"] = now
+            a["reason"] = "new-epoch-genesis-flat"
     state["lastMinute"]=minute
-    return {"campaign": CAMPAIGN, "version": VERSION, "modelOnly":True,"realOrders":False,
+    return {"campaign": campaign, "version": VERSION, "modelOnly":True,"realOrders":False,
             "state":state,"events":events,"checked":len(state["accounts"]),"priceCount":sum(
             (1 if mark(t,market["price"],fx["rate"])>0 and
              (1 if t["direction"]=="LONG" else -1)*(market["price"]-t["ko"])>0 else 0)

```

## Reproducible isolated unit test
Save the exact original as model_price_plan_original.py and patch to produce model_price_plan_candidate.py beside this test. Run Python locally.

```python
import copy, importlib.util, sys, types, unittest
from zoneinfo import ZoneInfo
from datetime import datetime, timezone
from pathlib import Path
profiles=['trend800nov','normal1000nov','ema3000nov','noema5000nov','trend1000dec','normal1000dec','early1000dec','early5m1000nov']
original=types.ModuleType('bob_classic_isolated_paper_classic_writer')
original.ACTIVE_PROFILES=profiles
original.CAPITAL={p:c for p,c in zip(profiles,[800,1000,3000,5000,1000,1000,1000,1000])}
original.ZONE=ZoneInfo('Europe/Zurich')
original.trading_date=lambda d: True
original.simulation=types.SimpleNamespace(stamp=lambda v:v,finite=lambda v:isinstance(v,(int,float)),background_push=types.SimpleNamespace(degiro_session=lambda n:'trading'))
sys.modules[original.__name__]=original
def load(name):
    p=Path(__file__).with_name(name+'.py')
    spec=importlib.util.spec_from_file_location(name,p)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
old=load('model_price_plan_original');new=load('model_price_plan_candidate')
START=int(datetime(2026,12,18,7,0,tzinfo=timezone.utc).timestamp()*1000)
def packet(at=START,state=None,campaign=None):
    now=at+1000
    x=dict(state=copy.deepcopy(state),ends={p:START+30*86400000 for p in profiles},scheduledTime=at,
       sample={'now':now,'classicMarket':{'priceFresh':True,'price':2000,'dataAt':now,'analysisBarAt':at,'learningPolicy':'entry-filter-v2-guarded:baseline'},
       'spots':{'is_genuine_xauusd_spot':True,'estimated':False,'spot_price_as_of':now,'xaus':2000},
       'classicInputStatus':'policy-confirmed','classicPolicy':{'issuedAt':at-1000,'expiresAt':now+60000,'sourceDigest':'2337776158b70c355fe7093c750988eb34f7f8d0c0a80a92b980254993fc341b'},'monitoring':{}},
       terms={'DE0000000001':dict(contractClockVersion=2,currency='EUR',underlying='XAU/USD',checked=now,direction='LONG',strike=1900,ko=1950,ratio=.1,termsBasis='fixed-classic-before-maturity',validBefore=None)},fx={'source':'BiQuote EUR/USD','rate':.9,'at':now})
    if campaign is not None:x['campaign']=campaign
    return x
# Deterministic stub of account strategy. Exact plan/identity/input guards remain native.
def process(a,*args):
    a['entries']+=1; a['cash']-=10; return [{'kind':'test-only'}]
old.process_account=process;new.process_account=process
class Checks(unittest.TestCase):
    def test_legacy_result_exactly_unchanged(self):
        self.assertEqual(old.plan_model(packet()),new.plan_model(packet()))
    def test_legacy_explicit(self):
        self.assertEqual(old.plan_model(packet()),new.plan_model(packet(campaign=new.CAMPAIGN)))
    def test_genesis_flat_balances_no_events(self):
        v=new.plan_model(packet(campaign=new.NEXT_CAMPAIGN));self.assertEqual(v['campaign'],new.NEXT_CAMPAIGN)
        self.assertEqual(v['checked'],8); self.assertTrue(all(not e for e in v['events'].values()))
        for p,a in v['state']['accounts'].items():
            self.assertEqual(a['cash'],original.CAPITAL[p]);self.assertEqual(a['equity'],a['cash'])
            self.assertIsNone(a['position']);self.assertEqual([a['realized'],a['fees'],a['entries'],a['exits'],a['unknown']],[0]*5)
    def test_second_tick_uses_unchanged_strategy(self):
        s=new.plan_model(packet(campaign=new.NEXT_CAMPAIGN))['state'];snapshot=copy.deepcopy(s)
        v=new.plan_model(packet(START+60000,s,new.NEXT_CAMPAIGN));self.assertEqual(s,snapshot)
        self.assertTrue(all(len(e)==1 for e in v['events'].values()))
    def test_cross_campaign_rejected(self):
        s=old.plan_model(packet())['state']
        with self.assertRaisesRegex(ValueError,'state identity'):new.plan_model(packet(START+60000,s,new.NEXT_CAMPAIGN))
    def test_old_packet_cannot_use_new_state(self):
        s=new.plan_model(packet(campaign=new.NEXT_CAMPAIGN))['state']
        with self.assertRaisesRegex(ValueError,'state identity'):new.plan_model(packet(START+60000,s))
    def test_unknown_campaign(self):
        with self.assertRaisesRegex(ValueError,'campaign identity'):new.plan_model(packet(campaign='arbitrary'))
    def test_replay_rejected(self):
        s=new.plan_model(packet(campaign=new.NEXT_CAMPAIGN))['state']
        with self.assertRaisesRegex(ValueError,'state identity'):new.plan_model(packet(START,s,new.NEXT_CAMPAIGN))
    def test_stale_input_blocks_genesis(self):
        p=packet(campaign=new.NEXT_CAMPAIGN);p['sample']['spots']['estimated']=True
        with self.assertRaisesRegex(ValueError,'unconfirmed model inputs'):new.plan_model(p)
    def test_bad_start_capital_contract(self):
        p=packet(campaign=new.NEXT_CAMPAIGN);p['ends'].pop(profiles[0])
        with self.assertRaisesRegex(ValueError,'campaign deadlines'):new.plan_model(p)
    def test_old_state_not_mutated(self):
        s=old.plan_model(packet())['state'];before=copy.deepcopy(s)
        new.plan_model(packet(START+60000,s));self.assertEqual(s,before)
if __name__=='__main__':unittest.main()

```
