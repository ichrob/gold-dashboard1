"""Compare the existing handset archive page with Cloudflare without changing its source."""
import argparse
import json
import os
from datetime import datetime, timezone
from urllib.parse import urlencode
from urllib.request import Request, build_opener

from bob_auth import NoRedirect
from candle_reliability import KEYS, FRAMES
from cloudflare_candle_history_receipt import HEX64, normalized_page
from gold_research_handoff import PAGE, archive_page

BASE = "https://bob-source-state.robsimon.workers.dev/v1/candle-history/"
MINUTE = 60000
MAX_PAGES = 4
MAX_BYTES = 1_500_000


def external_page(opener, token, manifest, at, cursor=None, deltas=(), *, key="biquote/1m"):
    """Read only original archived revisions; native D1 observations stay separate.

    The caller must establish manifest coverage before treating this result as
    equivalent to the former PostgreSQL history. No PostgreSQL fallback here.
    """
    if key not in KEYS:
        raise ValueError("invalid external archive series")
    step = FRAMES[key.split("/")[1]] * 60000
    if (not token or not HEX64.fullmatch(manifest)
            or len(deltas) > 8 or any(not HEX64.fullmatch(d) for d in deltas)
            or at.tzinfo is None or at > datetime.now(timezone.utc)):
        raise ValueError("invalid external archive comparison")
    closed = int(at.timestamp()*1000)//step*step
    if cursor is not None and (len(cursor) != 2 or type(cursor[0]) is not int
            or not 0 < cursor[0] < closed or cursor[0] % step
            or not isinstance(cursor[1],str) or not HEX64.fullmatch(cursor[1])):
        raise ValueError("invalid comparison cursor")
    before = closed if cursor is None else cursor[0]+step
    stamp = at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    headers = {"Authorization":"Bearer "+token, "User-Agent":"Bob-Private-Candle-History/1"}
    found = []
    for _ in range(MAX_PAGES):
        query = urlencode({"manifest":manifest,"asOf":stamp,"beforeOpenTime":before,"delta":deltas},
                          doseq=True)
        with opener.open(Request(BASE+key+"/page?"+query,headers=headers),timeout=6) as response:
            packed = response.read(MAX_BYTES+1)
        if len(packed)>MAX_BYTES:
            raise ValueError("external archive response exceeds budget")
        page = json.loads(packed)
        first, last = max(step,before-PAGE*step), before-step
        next_before = first if first>step else None
        if (page["key"]!=key or page["manifest"]!=manifest or page["asOf"]!=stamp
                or page["firstOpenTime"]!=first or page["lastOpenTime"]!=last
                or page["nextBeforeOpenTime"]!=next_before):
            raise ValueError("external archive page boundary mismatch")
        rows = normalized_page(page["archiveRevisions"],now=at.timestamp())
        if any(row["source_key"]!=key or not first<=row["open_time"]<=last
               or row["recorded_at"]>stamp for row in rows):
            raise ValueError("out-of-scope archive revision")
        for row in reversed(rows):
            ident = (row["open_time"],row["fingerprint"])
            if cursor is None or ident<tuple(cursor):
                found.append((*ident,row["payload"]))
        if len(found)>=PAGE or next_before is None:
            return found[:PAGE]
        before = next_before
    raise ValueError("external archive page not proven within request budget")


def compare_pages(at, manifest, deltas):
    import psycopg

    opener = build_opener(NoRedirect())
    token = os.environ["BOB_SOURCE_D1_TOKEN"]
    cursor = None
    result = []
    for _ in range(2):
        with psycopg.connect(os.environ["DATABASE_URL"],connect_timeout=5,
                             options="-c default_transaction_read_only=on -c statement_timeout=1500") as conn:
            expected = archive_page(conn, at, cursor)
        observed = external_page(opener,token,manifest,at,cursor,deltas)
        matched = expected==observed
        result.append({"postgresRows":len(expected),"externalRows":len(observed),"exact":matched})
        if not matched or len(expected)<PAGE:
            break
        cursor=list(expected[-1][:2])
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("as_of",type=datetime.fromisoformat)
    parser.add_argument("manifest")
    parser.add_argument("--delta",action="append",default=[])
    args=parser.parse_args()
    result=compare_pages(args.as_of,args.manifest,args.delta)
    print(json.dumps(result))
    if not all(page["exact"] for page in result):
        raise SystemExit(1)
