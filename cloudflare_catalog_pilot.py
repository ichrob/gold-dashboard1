"""Explicit single-cycle composition of the D1 and Queue catalog pilot.

No automatic schema migration, secrets discovery, scheduler or deployment.
Both usage snapshots must come from independently verified account-wide
measurements. The caller must prove resource identity, privacy, and scope.
Missing evidence leaves the pilot inactive. All original data remains local.
"""
import re

from cloudflare_d1_budget import reserve as reserve_d1
from cloudflare_queue_budget import reserve as reserve_queue
from cloudflare_d1_catalog import publish_summary
from cloudflare_research_extension import CATALOG_GET
from cloudflare_research_outbox import enqueue, dispatch_one
from cloudflare_queue_receiver import consume_one

# Deliberately pessimistic provisional storage increment for a small SQLite
# record and its index/pages; validate real page growth before activation.
STORAGE_FLOOR=128*1024
READ_ROWS=8
WRITE_ROWS=8


class CatalogPilot:
    """Use a dedicated autocommit DB session and explicit provider clients."""

    def __init__(self, conn, *, d1_snapshot, queue_snapshot, query, producer,
                 receiver, resource_identity_verified=False, scope_approved=False,
                 accounting_verified=False):
        self.conn=conn
        self.d1_snapshot=d1_snapshot
        self.queue_snapshot=queue_snapshot
        self.query=query
        self.producer=producer
        self.receiver=receiver
        self.ready=all(v is True for v in (resource_identity_verified,
                                          scope_approved,accounting_verified))

    def _reserve(self, ident, **usage):
        if not self.ready:
            return "pilot-unverified"
        keys=set(usage)
        if keys=={"catalog_read_operations"}:
            if type(usage["catalog_read_operations"]) is not int or usage["catalog_read_operations"]!=1:
                return "invalid-budget"
            return reserve_d1(self.conn,self.d1_snapshot,ident,requests=1,
                              rows_read=READ_ROWS,rows_written=0,storage_bytes=0)
        if keys=={"requests","rows_read","rows_written","storage_bytes"}:
            if (any(type(v) is not int or v<0 for v in usage.values())
                    or usage["requests"]!=2 or usage["rows_read"]!=READ_ROWS
                    or usage["rows_written"]!=WRITE_ROWS
                    or not 0<usage["storage_bytes"]<=17408):
                return "invalid-budget"
            return reserve_d1(self.conn,self.d1_snapshot,ident,requests=2,
                              rows_read=READ_ROWS,rows_written=WRITE_ROWS,
                              storage_bytes=max(STORAGE_FLOOR,usage["storage_bytes"]))
        if keys in ({"producer_operations","payload_bytes"},{"pull_operations"},{"ack_operations"}):
            return reserve_queue(self.conn,self.queue_snapshot,ident,**usage)
        return "invalid-budget"

    def _read_catalog(self, record_id):
        if not isinstance(record_id,str) or not re.fullmatch("[0-9a-f]{64}",record_id):
            raise ValueError("invalid-record-id")
        result=self.query(CATALOG_GET,(record_id,))
        if not isinstance(result,dict) or result.get("success") is not True:
            raise ValueError("catalog-read-unconfirmed")
        rows=result.get("results")
        fields=("kind","schema_version","content_sha256","summary_json")
        if (not isinstance(rows,list) or len(rows)!=1 or not isinstance(rows[0],dict)
                or set(rows[0])!=set(fields)):
            raise ValueError("catalog-read-unconfirmed")
        return (record_id,)+tuple(rows[0][k] for k in fields)

    def stage(self, kind, summary, reservation_id, *, source_verified=False):
        """Publish one approved derived record, then persist its local job."""
        if not self.ready:
            return {"status":"deferred"}
        receipt=publish_summary(kind,summary,reservation_id,query=self.query,
                 reserve=self._reserve,source_verified=source_verified,
                 external_scope_approved=True,private_catalog_verified=True)
        job_id=enqueue(self.conn,receipt["recordId"],"catalog-refresh",
                       catalog_readback_verified=receipt["readbackVerified"],
                       external_scope_approved=True)
        return {"status":"staged","jobId":job_id,"recordId":receipt["recordId"],
                "deletionPermitted":False}

    def dispatch(self):
        if not self.ready:
            return {"status":"deferred"}
        return dispatch_one(self.conn,reserve=self._reserve,send_once=self.producer.send_once,
                            provider_ready=True,free_plan_verified=True,external_scope_approved=True)

    def consume(self,attempt_id):
        if not self.ready:
            return {"status":"deferred"}
        return consume_one(self.conn,attempt_id,receiver=self.receiver,reserve=self._reserve,
                           read_catalog=self._read_catalog,provider_ready=True,
                           free_plan_verified=True,scope_approved=True)
