import copy, unittest
from datetime import datetime, timezone
import model_price_plan as old
import model_price_plan_candidate as new
start=int(datetime(2026,12,18,7,0,tzinfo=timezone.utc).timestamp()*1000)
def packet(minute=start,state=None,campaign=None,gold=2000,stop=1980,ready=True):
 now=minute+1000;market={'ready':ready,'priceFresh':True,'price':gold,'dataAt':now,'analysisBarAt':minute,'learningPolicy':'entry-filter-v2-guarded:baseline','direction':'LONG','score':90,'ruleVersion':'test-only','session':{'entryAllowed':True},'atr':10,'trendContext':{'available':True,'intact':True,'direction':'LONG'},'plan':{'kind':'candidate','unit':'USD/oz','entry':gold,'stop':stop,'target':gold+40,'direction':'LONG'}}
 v={'state':copy.deepcopy(state),'ends':{k:start+30*86400000 for k in new.CAPITAL},'scheduledTime':minute,
 'sample':{'now':now,'classicMarket':market,'spots':{'is_genuine_xauusd_spot':True,'estimated':False,'spot_price_as_of':now,'xaus':gold},'classicInputStatus':'policy-confirmed','classicPolicy':{'issuedAt':minute-1000,'expiresAt':now+60000,'sourceDigest':'2337776158b70c355fe7093c750988eb34f7f8d0c0a80a92b980254993fc341b'},'monitoring':{p:copy.deepcopy(market) for p in new.CAPITAL}},
 'terms':{'DE0000000001':{'contractClockVersion':2,'currency':'EUR','underlying':'XAU/USD','checked':now,'direction':'LONG','strike':1600,'ko':1700,'ratio':.1,'termsBasis':'fixed-classic-before-maturity','validBefore':None}},'fx':{'source':'BiQuote EUR/USD','rate':.9,'at':now}}
 if campaign:v['campaign']=campaign
 return v
def genesis():return new.plan_model(packet(campaign=new.NEXT_CAMPAIGN))['state']
class T(unittest.TestCase):
 def test_legacy_exact(self): self.assertEqual(old.plan_model(packet()),new.plan_model(packet()))
 def test_genesis(self):
  s=genesis(); self.assertEqual(len(s['accounts']),8)
  for k,a in s['accounts'].items():
   self.assertEqual(a['cash'],new.CAPITAL[k]);self.assertEqual(a['equity'],a['cash']);self.assertEqual(a['lastGoldAt'],start+1000)
   self.assertEqual([a['entries'],a['exits'],a['fees'],a['realized']],[0,0,0,0]);self.assertIsNone(a['position'])
 def test_actual_entry_exit_fees(self):
  g=genesis();v=new.plan_model(packet(start+60000,g,new.NEXT_CAMPAIGN));a=v['state']['accounts']['normal1000dec'];self.assertIsNotNone(a['position'])
  pos=a['position'];self.assertGreater(pos['units'],0);self.assertGreater(a['fees'],0);self.assertAlmostEqual(a['cash'],1000-pos['units']*pos['entryModelPrice']-a['fees'])
  x=new.plan_model(packet(start+120000,v['state'],new.NEXT_CAMPAIGN,gold=1970,stop=1950));b=x['state']['accounts']['normal1000dec'];self.assertIsNone(b['position']);self.assertEqual(b['exits'],1);self.assertGreater(b['fees'],a['fees']);self.assertAlmostEqual(b['equity'],b['cash'])
 def test_gap_unresolved_no_exit(self):
  v=new.plan_model(packet(start+60000,genesis(),new.NEXT_CAMPAIGN));a=v['state']['accounts']['normal1000dec']
  x=new.plan_model(packet(start+240000,v['state'],new.NEXT_CAMPAIGN));b=x['state']['accounts']['normal1000dec'];self.assertIsNotNone(b['position']);self.assertEqual(b['position']['unresolved'],'observed-spot-gap');self.assertEqual(b['exits'],0);self.assertEqual(b['cash'],a['cash'])
 def test_ko_no_fake_exit(self):
  v=new.plan_model(packet(start+60000,genesis(),new.NEXT_CAMPAIGN));x=new.plan_model(packet(start+120000,v['state'],new.NEXT_CAMPAIGN,gold=1690,stop=1650));a=x['state']['accounts']['normal1000dec'];self.assertEqual(a['position']['unresolved'],'observed-gold-barrier-crossing-not-issuer-event');self.assertEqual(a['exits'],0)
 def test_stale_fx_blocked(self):
  p=packet(campaign=new.NEXT_CAMPAIGN);p['fx']['at']-=61000
  with self.assertRaisesRegex(ValueError,'unconfirmed model inputs'):new.plan_model(p)
 def test_cross_campaign(self):
  s=old.plan_model(packet())['state']
  with self.assertRaisesRegex(ValueError,'state identity'):new.plan_model(packet(start+60000,s,new.NEXT_CAMPAIGN))
 def test_identifiers_separate(self):
  a=new.plan_model(packet(start+60000,genesis(),new.NEXT_CAMPAIGN))['state']['accounts']['normal1000dec']['position']['id']
  b=old.plan_model(packet(start+60000))['state']['accounts']['normal1000dec']['position']['id'];self.assertNotEqual(a,b)
 def test_replay(self):
  with self.assertRaisesRegex(ValueError,'state identity'):new.plan_model(packet(start,genesis(),new.NEXT_CAMPAIGN))
if __name__=='__main__':unittest.main()
