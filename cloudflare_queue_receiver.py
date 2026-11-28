"""Explicit, bounded Cloudflare queue pull/ack adapter for the catalog pilot.

Never enabled automatically. No credentials discovery, scheduler, bulk pull,
retry, or provider provisioning. Real operation budgets must be reserved by
the caller; no assumption that a free allowance is available.
"""
import json
import re
import urllib.request
from dataclasses import dataclass, field

from cloudflare_queue_transport import parse_hint
from cloudflare_catalog_consumer import process_catalog_refresh, acknowledge_completed

MAX_RESPONSE = 128 * 1024
LEASE_PATTERN = r"[A-Za-z0-9_.~+/=-]{1,4096}"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@dataclass(frozen=True)
class Delivery:
    payload: bytes = field(repr=False)
    lease_id: str = field(repr=False)
    job_id: str


class QueueReceiver:
    """Single-message REST pull; acknowledge only its exact validated lease."""

    def __init__(self, account_id, queue_id, token):
        for value in (account_id, queue_id):
            if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{32}", value):
                raise ValueError("invalid-provider-id")
        if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{16,256}", token):
            raise ValueError("invalid-token")
        self._url = ("https://api.cloudflare.com/client/v4/accounts/" + account_id
                     + "/queues/" + queue_id + "/messages/")
        self._token = token

    def _post(self, operation, payload):
        if operation not in ("pull", "ack"):
            raise ValueError("invalid-operation")
        req = urllib.request.Request(self._url + operation,
            data=json.dumps(payload,separators=(",",":")).encode("ascii"),
            method="POST",headers={"Authorization":"Bearer "+self._token,
                                   "Content-Type":"application/json"})
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
            with opener.open(req,timeout=15) as response:
                raw=response.read(MAX_RESPONSE+1)
            if len(raw)>MAX_RESPONSE:
                raise ValueError("response-size-limit")
            obj=json.loads(raw)
            if (not isinstance(obj,dict) or obj.get("success") is not True
                    or obj.get("errors") or not isinstance(obj.get("result"),dict)):
                raise ValueError("provider-response-unverified")
            return obj["result"]
        except Exception:
            raise RuntimeError("queue-request-unconfirmed") from None

    def pull_once(self):
        result=self._post("pull",{"batch_size":1,"visibility_timeout_ms":120000})
        messages=result.get("messages")
        if not isinstance(messages,list) or len(messages)>1:
            raise ValueError("unexpected-pull-batch")
        if not messages:
            return None
        item=messages[0]
        if not isinstance(item,dict):
            raise ValueError("invalid-delivery")
        body,lease=item.get("body"),item.get("lease_id")
        meta=item.get("metadata")
        if (not isinstance(body,str) or not body.isascii()
                or not isinstance(meta,dict) or meta.get("CF-Content-Type")!="text"
                or not isinstance(lease,str) or not re.fullmatch(LEASE_PATTERN,lease)):
            raise ValueError("delivery-format-unverified")
        payload=body.encode("ascii")
        job_id,_=parse_hint(payload)
        return Delivery(payload,lease,job_id)

    def ack_once(self,delivery):
        if not isinstance(delivery,Delivery):
            raise ValueError("invalid-delivery")
        job_id,_=parse_hint(delivery.payload)
        if job_id!=delivery.job_id or not re.fullmatch(LEASE_PATTERN,delivery.lease_id):
            raise ValueError("invalid-lease-binding")
        try:
            result=self._post("ack",{"acks":[{"lease_id":delivery.lease_id}],"retries":[]})
            return (type(result.get("ackCount")) is int and result["ackCount"]==1
                    and type(result.get("retryCount")) is int and result["retryCount"]==0
                    and not result.get("warnings"))
        except Exception:
            return False


def consume_one(conn,attempt_id,*,receiver,reserve,read_catalog,
                provider_ready=False,free_plan_verified=False,scope_approved=False):
    """Run at most one pull, one readback and one guarded acknowledgment.

    reserve is an independently verified, durable account-wide budget adapter
    covering queue pull, catalog readback and ack, including any metered
    retries/duplicates. No automatic retry or fallback. read_catalog must
    be authorized, fixed to the named immutable record, and bounded.
    """
    if not all(v is True for v in (provider_ready,free_plan_verified,scope_approved)):
        return {"status":"deferred"}
    if not isinstance(attempt_id,str) or not re.fullmatch("[A-Za-z0-9_-]{1,80}",attempt_id):
        raise ValueError("invalid-attempt-id")
    try:
        if reserve("pull-"+attempt_id,pull_operations=1)!="reserved":
            return {"status":"pull-budget-denied"}
        delivery=receiver.pull_once()
    except Exception:
        return {"status":"pull-unconfirmed"}
    if delivery is None:
        return {"status":"empty"}
    try:
        if not isinstance(delivery,Delivery):
            raise ValueError("invalid-delivery")
        job_id,hint=parse_hint(delivery.payload)
        if job_id!=delivery.job_id:
            raise ValueError("delivery-identity-mismatch")
        if hint["job_kind"]!="catalog-refresh":
            return {"status":"handler-unavailable"}
        if reserve("read-"+attempt_id,catalog_read_operations=1)!="reserved":
            return {"status":"catalog-read-budget-denied"}
        record=read_catalog(hint["record_id"])
        processed=process_catalog_refresh(conn,delivery.payload,record,scope_approved=True)
        if processed.get("catalogCompleted") is not True or processed.get("jobId")!=job_id:
            return {"status":"result-unconfirmed"}
        def ack_bound(lease):
            if lease!=delivery.lease_id:
                return False
            return receiver.ack_once(delivery)
        status=acknowledge_completed(conn,job_id,delivery.lease_id,reserve=reserve,
                ack_once=ack_bound,provider_ready=True,free_plan_verified=True,
                lease_binding_verified=True)
        return {"status":status,"catalogCompleted":True,"researchCompleted":False}
    except Exception:
        return {"status":"processing-unconfirmed"}
