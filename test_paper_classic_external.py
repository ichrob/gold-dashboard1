import unittest
from datetime import datetime
from decimal import Decimal
from unittest.mock import patch

import adaptive_learning as learn
import paper_classic_writer as writer


class ExternalClassicTest(unittest.TestCase):
    def test_collection_can_only_validate_before_activation(self):
        s=learn.initial(writer.EARLIEST)
        # Even the strongest possible selection result may only nominate a candidate.
        score=dict(scenarios={'stress':{'improvementPct':.02}})
        with patch.object(learn,'metrics',return_value=score),patch.object(learn,'sufficient',return_value=True),patch.object(learn,'advantage',return_value=True):
            selected=learn.transition(s,[],s['selectionEnds'])
        self.assertEqual((selected['phase'],selected['active']),('validation','baseline'))
        self.assertGreaterEqual(selected['validationEnds'],s['selectionEnds']+42*learn.DAY)
        rejected=learn.transition(s,[],s['selectionEnds'])
        self.assertEqual((rejected['phase'],rejected['active']),('cooldown','baseline'))

    def test_closing_date_and_entry_balance_tampering(self):
        end=datetime.fromtimestamp(writer.study_end(writer.EARLIEST)/1000,writer.ZONE)
        self.assertEqual(end.strftime('%Y-%m-%d %H:%M'),'2027-01-07 16:00')
        with self.assertRaises(ValueError):
            writer.reconcile_entry(800,dict(cash=400,equity=798),dict(quantity=51,ledgerFeesEur=1,
                ledgerCostsDebited=1.255,allocated=510),dict(bid=9.9,ask=10))
