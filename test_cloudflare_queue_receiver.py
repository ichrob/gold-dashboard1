"""Offline verification of the bounded pull/ack transport and orchestration."""
import json
import unittest
from unittest.mock import Mock, MagicMock, patch

from cloudflare_queue_receiver import QueueReceiver, Delivery, consume_one
from cloudflare_queue_transport import parse_hint
from cloudflare_research_extension import job_message


class ReceiverTests(unittest.TestCase):
    def setUp(self):
        self.payload=job_message("a"*64,"catalog-refresh")
        self.job_id=parse_hint(self.payload)[0]
        self.delivery=Delivery(self.payload,"lease-fixture",self.job_id)
        self.receiver=QueueReceiver("a"*32,"b"*32,"c"*32)

    def test_pull_one_text_message(self):
        result={"messages":[{"body":self.payload.decode("ascii"),"lease_id":"lease-fixture",
                             "metadata":{"CF-Content-Type":"text"}}]}
        with patch.object(self.receiver,"_post",return_value=result) as post:
            self.assertEqual(self.receiver.pull_once(),self.delivery)
            post.assert_called_once_with("pull",{"batch_size":1,"visibility_timeout_ms":120000})
        self.assertNotIn("lease-fixture",repr(self.delivery))
        self.assertNotIn("catalog-refresh",repr(self.delivery))

    def test_empty_and_invalid_format(self):
        with patch.object(self.receiver,"_post",return_value={"messages":[]}):
            self.assertIsNone(self.receiver.pull_once())
        for result in ({"messages":[{},{}]},{"messages":[{}]},
                       {"messages":[{"body":self.payload.decode(),"lease_id":"lease-fixture",
                                     "metadata":{"CF-Content-Type":"json"}}]}):
            with patch.object(self.receiver,"_post",return_value=result):
                with self.assertRaises(ValueError):
                    self.receiver.pull_once()

    def test_ack_checks_count_and_warnings(self):
        for result,expected in [
            ({"ackCount":1,"retryCount":0,"warnings":{}},True),
            ({"ackCount":0,"retryCount":0,"warnings":{}},False),
            ({"ackCount":True,"retryCount":0},False),
            ({"ackCount":1,"retryCount":1},False),
            ({"ackCount":1,"retryCount":0,"warnings":{"lease-fixture":"expired"}},False)]:
            with patch.object(self.receiver,"_post",return_value=result) as post:
                self.assertEqual(self.receiver.ack_once(self.delivery),expected)
                post.assert_called_once_with("ack",{"acks":[{"lease_id":"lease-fixture"}],"retries":[]})

    def test_invalid_binding_never_sends(self):
        with patch.object(self.receiver,"_post") as post:
            with self.assertRaises(ValueError):
                self.receiver.ack_once(Delivery(self.payload,"lease-fixture","b"*64))
            post.assert_not_called()

    def test_network_ambiguity_no_retry(self):
        with patch("cloudflare_queue_receiver.urllib.request.build_opener") as build:
            build.return_value.open.side_effect=TimeoutError("fixture")
            with self.assertRaisesRegex(RuntimeError,"^queue-request-unconfirmed$"):
                self.receiver.pull_once()
            build.return_value.open.assert_called_once()

    def test_response_and_fixed_endpoint(self):
        with patch("cloudflare_queue_receiver.urllib.request.build_opener") as build:
            response=MagicMock()
            response.read.return_value=b'{"success":true,"errors":[],"result":{"messages":[]}}'
            build.return_value.open.return_value.__enter__.return_value=response
            self.assertIsNone(self.receiver.pull_once())
            call=build.return_value.open.call_args
            self.assertEqual(call.args[0].full_url,"https://api.cloudflare.com/client/v4/accounts/"+("a"*32)+"/queues/"+("b"*32)+"/messages/pull")
            self.assertEqual(json.loads(call.args[0].data),{"batch_size":1,"visibility_timeout_ms":120000})


class OrchestrationTests(unittest.TestCase):
    def setUp(self):
        self.payload=job_message("a"*64,"catalog-refresh")
        self.job_id=parse_hint(self.payload)[0]
        self.receiver=Mock()
        self.receiver.pull_once.return_value=Delivery(self.payload,"lease-fixture",self.job_id)
        self.reserve=Mock(return_value="reserved")
        self.read=Mock(return_value=("fixture",))
        self.flags=dict(receiver=self.receiver,reserve=self.reserve,read_catalog=self.read,
                        provider_ready=True,free_plan_verified=True,scope_approved=True)

    def consume(self,**kwargs):
        return consume_one(Mock(),"fixture-attempt",**{**self.flags,**kwargs})

    def test_no_budget_no_pull(self):
        self.reserve.return_value="denied"
        self.assertEqual(self.consume()["status"],"pull-budget-denied")
        self.receiver.pull_once.assert_not_called()

    def test_scope_denial(self):
        self.assertEqual(self.consume(scope_approved=False)["status"],"deferred")
        self.reserve.assert_not_called()

    def test_no_read_budget_no_processing(self):
        self.reserve.side_effect=["reserved","denied"]
        self.assertEqual(self.consume()["status"],"catalog-read-budget-denied")
        self.read.assert_not_called()
        self.receiver.ack_once.assert_not_called()

    def test_unverified_result_never_acked(self):
        with patch("cloudflare_queue_receiver.process_catalog_refresh",return_value={"catalogCompleted":False}):
            self.assertEqual(self.consume()["status"],"result-unconfirmed")
        self.receiver.ack_once.assert_not_called()

    def test_exact_lease_bound_after_result(self):
        def confirm(conn,job,lease,**kwargs):
            self.assertEqual(job,self.job_id)
            self.assertEqual(lease,"lease-fixture")
            self.assertFalse(kwargs["ack_once"]("other-lease"))
            return "acked" if kwargs["ack_once"](lease) else "unconfirmed"
        self.receiver.ack_once.return_value=True
        with patch("cloudflare_queue_receiver.process_catalog_refresh",
                   return_value={"catalogCompleted":True,"jobId":self.job_id}),patch(
                   "cloudflare_queue_receiver.acknowledge_completed",side_effect=confirm):
            result=self.consume()
        self.assertEqual(result["status"],"acked")
        self.assertFalse(result["researchCompleted"])
        self.receiver.ack_once.assert_called_once_with(self.receiver.pull_once.return_value)


if __name__=="__main__":
    unittest.main()
