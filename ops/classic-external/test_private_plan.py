"""Subprocess probe of the bundled modules without any checkout on sys.path."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

package = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(package))
def offline(event, args):
    if event.startswith('socket.') or event in ('subprocess.Popen','os.system'):
        raise AssertionError('Unexpected external I/O')
sys.addaudithook(offline)

from bob_classic_isolated_paper_classic_cloudflare import plan_slot
from bob_classic_isolated_sg_chf import convert_analysis
from bob_classic_isolated_sg_quotes import frozen_fx
now = datetime(2026,12,8,11,tzinfo=timezone.utc)
at = now.isoformat()
chart = dict(chartEvidence=dict(currency='CHF',bid=1,ask=2,pointAt=at))
fx = dict(result='success',base='USD',market_session='open',sources={'EUR':'live','CHF':'live'},
          rates={'EUR':0.9,'CHF':0.8},data_updated_at=at,effective_at={'EUR':at,'CHF':at})
assert 'chartEvidence' not in convert_analysis(chart,now=now)
t=frozen_fx.set(fx)
try:
    assert convert_analysis(chart,now=now)['chartEvidence']['bid']==1.125
finally:
    frozen_fx.reset(t)
req=json.load(sys.stdin)
# Unchanged legacy economic-model equivalence, not a deployed entry route.
# The private runtime's stronger entry gate is tested separately.
token=frozen_fx.set(json.loads(req['observationJson'])['sample'].get('issuerFx'))
try:
    result=plan_slot(req['snapshot'],req['observationJson'])
finally:
    frozen_fx.reset(token)
    assert frozen_fx.get() is None
print(json.dumps(result,separators=(',',':'),allow_nan=False))

