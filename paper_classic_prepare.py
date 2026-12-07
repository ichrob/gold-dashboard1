"""Prepare the external inputs on the owner device from its verified local handoff."""
import argparse
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import adaptive_learning as learning
from paper_classic_writer import COHORT, ROOT, encoded
from product_quotes import valid_isin

EXPORT='7cb96b1e06beaa53dce3a76d7239c8533cf5c8ded7cd0cc534a1efb9d6198f1d'
EXPECTED='2337776158b70c355fe7093c750988eb34f7f8d0c0a80a92b980254993fc341b'
SOURCE=Path.home()/'bob-sicher/kontoexport-20261206/paper-konten.zip'


def field(raw):
    escapes={b'b':b'\b',b'f':b'\f',b'n':b'\n',b'r':b'\r',b't':b'\t',b'v':b'\v',b'\\':b'\\'}
    return re.sub(rb'\\(.)',lambda m:escapes[m[1]],raw).decode()


def read_verified_export():
    with SOURCE.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=EXPORT: raise ValueError('wrong source export')
        with zipfile.ZipFile(f) as z:
            manifest=json.loads(z.read('manifest.json'))
            proof=feed=None
            for t in manifest['tables']:
                table=t['name']
                if table not in ('bob_rule_learning','bob_paper_products'): continue
                data=z.read(t['file'])
                if hashlib.sha256(data).hexdigest()!=t['sha256']: raise ValueError('segment digest')
                for row in data.splitlines():
                    values=dict(zip([c[0] for c in t['columns']],row.split(b'\t'),strict=True))
                    if table=='bob_paper_products' and values['id']==b'1':
                        payload=json.loads(field(values['payload']))
                        feed=payload
                    if table=='bob_rule_learning' and values['id']==learning.ID.encode():
                        state=json.loads(field(values['state']))
                        if state['protocol']!=learning.PROTOCOL: raise ValueError('protocol changed')
                        proof=dict(kind='classic-verified-collection-v1',cohort=COHORT,sourceSha256=EXPORT,
                            segmentSha256=t['sha256'],protocolSha256=hashlib.sha256(encoded(state['protocol']).encode()).hexdigest(),
                            snapshotAt=int(datetime.fromisoformat(manifest['sourceCreatedAt']).timestamp()*1000),
                            state={k:state[k] for k in ('phase','active','startedAt','selectionEnds','validationEnds','lastCheckedAt','campaign')})
    if proof is None or hashlib.sha256(encoded(proof).encode()).hexdigest()!=EXPECTED: raise ValueError('proof mismatch')
    if not isinstance(feed,dict) or not feed.get('products') or len(feed['products'])>12: raise ValueError('source product universe missing')
    return proof,feed


def prepare():
    proof,feed=read_verified_export()
    products=feed['products']
    ROOT.mkdir(exist_ok=True,parents=True,mode=0o700)
    for name,content in [('policy.json',encoded(proof)),('products.json',encoded(dict(products=products)))]:
        dest=ROOT/name
        if dest.exists() and dest.read_text()!=content:
            if name!='products.json': raise ValueError('existing input differs: '+name)
            installed=json.loads(dest.read_text())
            validate_installed(installed,datetime.now(timezone.utc))
            products=installed['products']  # retain the verified newer handoff
        if not dest.exists():
            tmp=ROOT/(name+'.'+str(os.getpid())+'.tmp')
            tmp.write_text(content);os.replace(tmp,dest)
    print(json.dumps(dict(verified=True,products=len(products),policyDigest=EXPECTED)))


MAX_PRODUCT_BYTES=256_000


def digest_bytes(raw):
    return hashlib.sha256(raw).hexdigest()


def utc_stamp(value):
    if not isinstance(value,str): raise ValueError('missing list source time')
    t=datetime.fromisoformat(value.replace('Z','+00:00'))
    if t.tzinfo is None: raise ValueError('missing list source timezone')
    return t.astimezone(timezone.utc)


def product_revision(feed):
    # Same identity revision contract as list_corrections.version; the full
    # source SHA additionally pins all product fields, not only identifiers.
    return digest_bytes(json.dumps([feed.get('listUploadedAt'),
        feed.get('listCorrection'),sorted(p.get('isin','') for p in feed['products'])],
        sort_keys=True).encode())


def validated_product_feed(feed, now):
    if not isinstance(feed,dict) or feed.get('listOrigin')!='degiro-screenshot':
        raise ValueError('original list source missing')
    products=feed.get('products')
    if not isinstance(products,list) or not 1<=len(products)<=12:
        raise ValueError('invalid source product universe')
    if any(not isinstance(p,dict) or not valid_isin(p.get('isin')) for p in products):
        raise ValueError('unverified product identity')
    if len({p['isin'] for p in products})!=len(products):
        raise ValueError('duplicate product identity')
    uploaded=utc_stamp(feed.get('listUploadedAt'))
    correction=feed.get('listCorrection')
    corrected=None
    if correction is not None:
        if not isinstance(correction,dict) or not re.fullmatch(r'[0-9a-f]{64}',str(correction.get('previousVersion',''))):
            raise ValueError('invalid list correction provenance')
        corrected=utc_stamp(correction.get('at'))
        if corrected<uploaded: raise ValueError('invalid list correction time')
    if any(t is not None and t.timestamp()>now.timestamp()+120 for t in (uploaded,corrected)):
        raise ValueError('future list source time')
    # Confirm JSON-native finite product data without altering any fields.
    encoded(products)
    return dict(revision=product_revision(feed),sourceAt=feed['listUploadedAt'],
                correctionAt=correction.get('at') if correction else None,
                productsSha256=digest_bytes(encoded(products).encode()))


def validate_installed(value, now):
    if not isinstance(value,dict) or not isinstance(value.get('products'),list) or not 1<=len(value['products'])<=12:
        raise ValueError('installed list invalid')
    products=value['products']
    if any(not isinstance(p,dict) or not valid_isin(p.get('isin')) for p in products) or len({p['isin'] for p in products})!=len(products):
        raise ValueError('installed identities invalid')
    evidence=value.get('provenance')
    if not isinstance(evidence,dict) or evidence.get('kind')!='classic-local-verified-product-list-v1':
        raise ValueError('installed list provenance missing')
    for key in ('revision','sourceSha256','productsSha256'):
        if not re.fullmatch(r'[0-9a-f]{64}',str(evidence.get(key,''))): raise ValueError('invalid installed list provenance')
    if evidence['productsSha256']!=digest_bytes(encoded(value['products']).encode()):
        raise ValueError('installed list digest mismatch')
    if evidence.get('sourceOrigin')!='degiro-screenshot':raise ValueError('installed list source missing')
    uploaded=utc_stamp(evidence.get('sourceAt'))
    corrected=utc_stamp(evidence['correctionAt']) if evidence.get('correctionAt') else None
    if corrected is not None and corrected<uploaded: raise ValueError('invalid installed correction time')
    if any(t is not None and t.timestamp()>now.timestamp()+120 for t in (uploaded,corrected)):
        raise ValueError('future installed list source time')
    if evidence.get('sourceUpdatedAt') is not None:
        changed_at=utc_stamp(evidence['sourceUpdatedAt'])
        if changed_at<(corrected or uploaded) or changed_at.timestamp()>now.timestamp()+120:
            raise ValueError('invalid installed update clock')
    return evidence


def refresh_products(source, expected_sha, expected_revision, now=None, *, source_updated_at=None, previous_products_sha=None):
    """Only a local, already authenticated Bob list handoff may be imported.

    The expected full SHA and original list revision must be obtained from
    that independently verified handoff. No downloads, authentication changes,
    quote promotion, account writes or additional booking processes occur.
    """
    now=now or datetime.now(timezone.utc)
    if not all(re.fullmatch(r'[0-9a-f]{64}',str(v)) for v in (expected_sha,expected_revision)):
        raise ValueError('missing verified list digest or revision')
    with Path(source).open('rb') as stream:
        raw=stream.read(MAX_PRODUCT_BYTES+1)
    if not raw or len(raw)>MAX_PRODUCT_BYTES or digest_bytes(raw)!=expected_sha:
        raise ValueError('wrong product handoff digest or size')
    feed=json.loads(raw)
    candidate=validated_product_feed(feed,now)
    if candidate['revision']!=expected_revision:
        raise ValueError('wrong original list revision')
    # Independently verified source row's update clock, not upload or quote time.
    if previous_products_sha is not None and (source_updated_at is None or
            not re.fullmatch(r'[0-9a-f]{64}',str(previous_products_sha))):
        raise ValueError('invalid predecessor proof')
    if source_updated_at is not None:
        changed_at=utc_stamp(source_updated_at)
        if changed_at<utc_stamp(candidate['correctionAt'] or candidate['sourceAt']) or changed_at.timestamp()>now.timestamp()+120:
            raise ValueError('invalid source update clock')
        candidate['sourceUpdatedAt']=source_updated_at
    dest=ROOT/'products.json'
    # Serialize with the existing normal cycle and any concurrent local update.
    # Do not create a second lock, initialize a ledger, or stop the session.
    with (ROOT/'writer.lock').open('rb') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        # Only the already registered ledger owner may install a new list.
        # Read-only URI cannot create, initialize or modify the account file.
        with sqlite3.connect((ROOT/'ledger.sqlite3').as_uri()+'?mode=ro',uri=True,timeout=1) as db:
            db.execute('PRAGMA query_only=ON')
            if db.execute('SELECT cohort,owner FROM writer_identity').fetchall()!=[(COHORT,(ROOT/'owner').read_text().strip())]:
                raise ValueError('wrong registered ledger')
        previous=json.loads(dest.read_text())
        if 'provenance' in previous:
            old=validate_installed(previous,now)
        else:
            # Legacy installed products.json had no generation. Its exact rows
            # must match the already verified original export before upgrading.
            _,seed=read_verified_export()
            if encoded(previous)!=encoded(dict(products=seed['products'])):
                raise ValueError('legacy list does not match verified original')
            old=validated_product_feed(seed,now)
        old_at,new_at=utc_stamp(old['sourceAt']),utc_stamp(candidate['sourceAt'])
        if new_at<old_at:raise ValueError('older product list')
        if candidate['revision']==old['revision']:
            old_clock=utc_stamp(old['sourceUpdatedAt']) if old.get('sourceUpdatedAt') else None
            new_clock=utc_stamp(source_updated_at) if source_updated_at is not None else None
            identical=candidate['productsSha256']==old['productsSha256']
            if not identical:
                # Identity revision alone does not authorize different payloads.
                # First establish the clock with the exact current payload;
                # then require the authenticated predecessor and strictly newer row time.
                if (old_clock is None or new_clock is None or new_clock<=old_clock or
                        previous_products_sha!=old['productsSha256']):
                    raise ValueError('conflicting unchanged list revision')
            elif 'provenance' in previous and (new_clock is None or (old_clock is not None and new_clock<=old_clock)):
                return dict(status='duplicate',revision=old['revision'])
        elif new_at==old_at:
            correction=feed.get('listCorrection') or {}
            if (correction.get('previousVersion')!=old['revision'] or
                    not candidate['correctionAt'] or
                    utc_stamp(candidate['correctionAt'])<=utc_stamp(old.get('correctionAt') or old['sourceAt'])):
                raise ValueError('unverified same-generation list change')
        evidence=dict(candidate,kind='classic-local-verified-product-list-v1',
                      sourceSha256=expected_sha,sourceOrigin='degiro-screenshot')
        payload=encoded(dict(products=feed['products'],provenance=evidence))
        tmp=None
        try:
            with tempfile.NamedTemporaryFile(mode='w',dir=ROOT,prefix='.products-',delete=False) as stream:
                tmp=Path(stream.name); stream.write(payload); stream.flush(); os.fsync(stream.fileno())
            os.replace(tmp,dest)
        finally:
            if tmp is not None and tmp.exists():tmp.unlink()
        return dict(status='updated',revision=candidate['revision'])


if __name__=='__main__':
    os.umask(0o077)
    parser=argparse.ArgumentParser()
    parser.add_argument('--product-handoff',type=Path)
    parser.add_argument('--expected-sha')
    parser.add_argument('--expected-revision')
    parser.add_argument('--source-updated-at', help='independently verified original row update clock')
    parser.add_argument('--previous-products-sha', help='independently verified predecessor product payload digest')
    args=parser.parse_args()
    if args.product_handoff is None:
        if args.expected_sha or args.expected_revision or args.source_updated_at or args.previous_products_sha:parser.error('product handoff required')
        prepare()
    else:
        if not args.expected_sha or not args.expected_revision:parser.error('verified handoff SHA and revision required')
        print(json.dumps(refresh_products(args.product_handoff,args.expected_sha,args.expected_revision,
            source_updated_at=args.source_updated_at,previous_products_sha=args.previous_products_sha)))

