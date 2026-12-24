import unittest
from contextlib import contextmanager
from unittest.mock import Mock
import trade_completion_notice as notice


class CompletionNoticeTests(unittest.TestCase):
    def test_enqueue_is_exact_opted_in_identity_and_deduplicated(self):
        conn=Mock()
        notice.enqueue(conn,'fixture-trade')
        sql,args=conn.execute.call_args.args
        self.assertIn('trade_enabled=TRUE AND active_trade=TRUE',sql)
        self.assertIn("background_config->'trade'->>'tradeId' IS NULL OR",sql)
        self.assertIn('ON CONFLICT DO NOTHING',sql)
        self.assertIn("trade_enabled=TRUE AND jsonb_typeof(background_state->'portfolioSeen')='array'",sql)
        self.assertIn("background_state->'portfolioSeen' ? %s",sql)
        self.assertEqual(args,('fixture-trade',)*8)

    def test_claim_commits_before_send_and_acceptance_is_not_display(self):
        conn=Mock()
        conn.execute.return_value.fetchall.return_value=[('fixture-trade',1,{'endpoint':'fixture'})]
        @contextmanager
        def db():yield conn
        def send(subscription,message,ttl):
            conn.commit.assert_called_once()
            self.assertEqual(message['data']['kind'],'trade-closure')
            self.assertEqual(message['data']['tradeId'],'fixture-trade')
            self.assertEqual(ttl,180)
            return True
        self.assertEqual(notice.deliver(db,send),1)
        self.assertEqual(conn.commit.call_count,2)
        self.assertIn('SKIP LOCKED',conn.execute.call_args_list[0].args[0])
        self.assertIn("status='provider-accepted'",conn.execute.call_args_list[-1].args[0])

    def test_ambiguous_delivery_is_not_retried_or_claimed_success(self):
        conn=Mock()
        conn.execute.return_value.fetchall.return_value=[('fixture-trade',1,{})]
        @contextmanager
        def db():yield conn
        send=Mock(side_effect=TimeoutError)
        self.assertEqual(notice.deliver(db,send),0)
        send.assert_called_once()
        self.assertEqual(conn.execute.call_count,1)
        self.assertIn("status='attempt-unconfirmed'",conn.execute.call_args.args[0])
        self.assertIn("n.status='pending'",conn.execute.call_args.args[0])
        self.assertEqual(notice.message('fixture',1)['tag'],notice.message('fixture',2)['tag'])
        self.assertNotEqual(notice.message('fixture',1)['tag'],notice.message('other',1)['tag'])

