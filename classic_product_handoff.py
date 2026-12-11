"""Transport the committed source list in Bob's existing private audit transfer.

The audit is corroboration of list identity only. Neither the audit nor
handset display data supplies an exchange quote. No database/network calls.
"""
import hashlib
import json
from datetime import datetime, timezone
from product_quotes import valid_isin


def encode_list(feed, audit, binding):
    if not isinstance(feed, dict) or not isinstance(audit, dict):
        return None
    if feed.get('listOrigin') != 'degiro-screenshot' or not feed.get('listUploadedAt') or (
            feed['listUploadedAt'] != audit.get('listUploadedAt')):
        return None
    rows, items = feed.get('products'), audit.get('items')
    if not isinstance(rows, list) or not 1 <= len(rows) <= 12 or not isinstance(items, list):
        return None
    def identities(values):
        return [r.get('isin') if isinstance(r, dict) else None for r in values]
    ids = identities(rows)
    if (not all(isinstance(s, str) and valid_isin(s) for s in ids)
            or len(set(ids)) != len(ids) or len(items) != len(ids)
            or set(ids) != set(i for i in identities(items) if isinstance(i, str))):
        return None
    try:
        stamp=datetime.fromisoformat(feed['listUploadedAt'].replace('Z','+00:00'))
        checked=datetime.fromisoformat(audit['lastCheckedAt'].replace('Z','+00:00'))
        if stamp.utcoffset() is None or checked.utcoffset() is None or stamp>checked:
            return None
        # The same serialized source bytes and original correction metadata go
        # all the way to the consumer; never reconstruct instruments from audit.
        raw=json.dumps(feed,ensure_ascii=False,separators=(',',':'),sort_keys=True,allow_nan=False)
        data=raw.encode()
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
        return None
    if len(data)>180000:
        return None
    tag='sha256-v1:'+hashlib.sha256(b'bob-product-feed-v1\0'+data).hexdigest()
    if binding != tag:
        return None
    return dict(auditFeedBinding=tag,schema='classic-committed-list-v1',listJson=raw,
                listSha256=hashlib.sha256(data).hexdigest())

def model_terms(feed, observed, at):
    """Use Bob's existing contract validator. No provider fetch and no broker flags."""
    from price_continuity import research_model
    out = {}
    for row in feed['products']:
        isin = row['isin']
        q = observed.get(isin)
        if not isinstance(q, dict) or q.get('isin') != isin:
            continue
        try:
            checked = datetime.fromisoformat(q['checkedAt'].replace('Z', '+00:00'))
            if checked.utcoffset() is None or not 0 <= (at-checked).total_seconds() <= 90:
                continue
            if q.get('productVerified') is not True or q.get('sourceDisabled') or (
                    q.get('metadata') or {}).get('currency') != 'EUR':
                continue
            model=research_model(q, at)
            if not model or model.get('isin') != isin or model.get('verifiedSimpleTurbo') is not True:
                continue
            if row.get('productDirection',row.get('direction')) not in (None,model['direction']):
                continue
            out[isin]={k:model[k] for k in ('isin','direction','underlying','ratio','strike','ko','classification','tradingEndAt')}
            out[isin]['checkedAt']=checked.isoformat()
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
            continue
    return out
