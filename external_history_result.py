"""Publish immutable snapshot results and read the latest through Bob's private status route."""
import hashlib
import json
import os
import struct
import time
from datetime import datetime

# A private fixed key beneath the existing storage-health view. The ordinary
# default storage report and filtered user queries never use this key.
KEY = hashlib.sha256(b'bob-external-history-v1').hexdigest()


def publish(result):
    from history_turso_index import execute
    at = datetime.fromisoformat(result['archiveAt']).timestamp()
    if result['missingTables'] or at > time.time()+5:
        raise ValueError('Incomplete or future snapshot')
    execute("""INSERT INTO bob_current_status_v2(name,key,ord,stamp,payload)
        VALUES('storage-health',?,?,?,?) ON CONFLICT(name,key) DO UPDATE SET
        ord=excluded.ord,stamp=excluded.stamp,payload=excluded.payload
        WHERE excluded.ord>bob_current_status_v2.ord""",
        (KEY,struct.pack('>d',at).hex(),str(at),json.dumps(result,sort_keys=True)))


def current():
    from status_views import rpc
    since = time.time()-86400
    try:
        packet = rpc({'op':'read','views':[{'name':'storage-health','key':KEY,'since':since}]})
        row = packet['storage-health']
        result = row['report']
        at = datetime.fromisoformat(result['archiveAt']).timestamp()
        if row['at'] == at and since <= at <= time.time()+5 and result['missingTables'] == []:
            return result
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return {}


def enabled():
    return os.getenv('BOB_EXTERNAL_HISTORY_REPORTS') == '1'
