"""Private, bounded handset list-image handoff; never product/trade approval."""
import base64
import hashlib
import json
import re
import struct
import math
from datetime import datetime
from android_telemetry import token_hash

MAX_BODY=8100000

# Product-screen reading is only supplementary. A complete, non-expired source
# snapshot is NEVER re-read just because its ISIN appeared in a new list.
DETAIL_FIELDS = ('Geld', 'Brief', 'Anzeigezeit', 'Hebel', 'KO-Schwelle',
                 'Basispreis', 'Bv', 'Währung')

def confirmed_terminal(product, isin):
    q = product.get('quote') if isinstance(product, dict) else None
    if isinstance(product, dict) and product.get('isin') not in (None, isin):
        return False
    from public_product_terms import TERMINAL
    official = TERMINAL.get(isin, {})
    if (official.get('status') == 'knocked_out'
            and official.get('source','').startswith('BNP Paribas · offizielle')
            and official.get('confirmedOn')
            and official.get('sourceUrl') ==
                'https://derivate.bnpparibas.com/product-details/'+isin+'/'):
        # A contradictory exact verified active issuer report must be reviewed,
        # not silently hidden by a stale local selection. No order is allowed.
        if isinstance(q,dict) and q.get('productVerified') is True:
            if q.get('isin') != isin:
                return False
            meta = q.get('metadata')
            if isinstance(meta,dict) and meta.get('status') == 1:
                return False
        return True
    if not isinstance(q, dict) or q.get('isin') != isin or q.get('productVerified') is not True:
        return False
    meta = q.get('metadata')
    status = meta.get('status') if isinstance(meta, dict) else None
    return type(status) is int and bool(status & (2 | 8 | 16 | 32))


def reader_terminal_isins(conn, products, now):
    """Use existing issuer terminal proofs only for bounded read scheduling.

    A new screenshot does not revive an exact, issuer-terminated ISIN. This
    does not copy old quotes/terms or change audit-generation/trading gates.
    Fresh contradictory verified product evidence always wins.
    """
    available=conn.execute("SELECT to_regclass('bob_degiro_product_audit')").fetchone()
    if not available or not available[0]:
        return set()
    from degiro_product_audit import load
    audit=load(conn, now*1000) or {}
    try:
        checked=datetime.fromisoformat(audit.get('lastCheckedAt','').replace('Z','+00:00'))
        if checked.tzinfo is None or not 0 <= now-checked.timestamp() <= 14*3600:
            return set()
    except (ValueError,TypeError,AttributeError,OverflowError):
        return set()
    by_id={p.get('isin'):p for p in products if isinstance(p,dict)}
    terminal=set()
    for item in audit.get('items',[]):
        if not isinstance(item,dict) or item.get('isin') not in by_id:
            continue
        isin=item['isin']; proof=item.get('sourceStatusEvidence')
        if not isinstance(proof,dict):continue
        raw=proof.get('issuerRawStatus')
        from public_product_terms import TERMINAL
        official=TERMINAL.get(isin, {})
        # SG's original raw terminal bitmask remains supported. BNP's two
        # explicitly verified, dated issuer KO records have no SG raw field.
        # An arbitrary closed market, old bid/ask or uploaded screenshot
        # must never suppress a live product read.
        raw_terminal=(type(raw) is int and bool(raw & (2|8|16|32)))
        exact_issuer_knockout=(official.get('status')=='knocked_out'
            and official.get('source','').startswith('BNP Paribas · offizielle')
            and proof.get('terminalKind')=='knocked_out'
            and proof.get('terminalDate')==official.get('confirmedOn')
            and proof.get('terminalSourceUrl')==official.get('sourceUrl'))
        # BNP's own exact verified product record can report terminal status
        # dynamically, without an SG raw bitmask or a pre-enrolled KO date.
        # This is only a bounded reader-scheduling decision, never proof of
        # the cause/date of termination or an execution/approval claim.
        dynamic_bnp_terminal=(item.get('source')=='BNP Paribas · offizielle Produktdaten'
            and item.get('identityEvidence')=='source-matched'
            and proof.get('issuerQuoteFailureProvider')=='BNP'
            and proof.get('secondaryInactive') is False
            and raw is None)
        if (item.get('state')!='terminated' or proof.get('issuerVerified') is not True
                or proof.get('issuerTerminal') is not True or type(proof.get('issuerStatus')) is not int
                or proof['issuerStatus']!=2 or not (raw_terminal or exact_issuer_knockout or dynamic_bnp_terminal)):
            continue
        q=by_id[isin].get('quote')
        if isinstance(q,dict) and q.get('productVerified') is True:
            # Even an ambiguous/conflicting verified identity must not be skipped.
            if not confirmed_terminal(by_id[isin],isin):continue
        terminal.add(isin)
    return terminal


def refresh_plan(items, products, selected, terminal_isins=()):
    from product_quotes import valid_isin
    if (not isinstance(selected, list) or not 1 <= len(selected) <= 3 or
            any(not isinstance(i, str) or not valid_isin(i) for i in selected) or
            len(set(selected)) != len(selected)):
        raise ValueError('Select one to three distinct ISINs')
    universe = {x.get('isin') for x in items if isinstance(x, dict) and
                not (isinstance(x.get('listRow'), dict) and x['listRow'].get('excluded'))}
    if not set(selected) <= universe:
        raise ValueError('Refresh outside owned list')
    by_id = {p.get('isin'): p for p in products if isinstance(p, dict)}
    return [{'isin': i, 'missingFields': ['Geld', 'Brief', 'Anzeigezeit', 'Hebel']}
            for i in selected if i not in terminal_isins and not confirmed_terminal(by_id.get(i, {}), i)]


def detail_plan(items, products, now, terminal_isins=()):
    """Request only still-missing/expired fields, preserving exact list order.

    This is a read-only *research* plan, never a trading approval. Original
    source clocks are required; an upload timestamp is not a quote time.
    """
    from product_quotes import valid_isin
    by_id = {p.get('isin'): p for p in products if isinstance(p, dict)}
    result, seen = [], set()

    def positive(v):
        return type(v) in (int, float) and math.isfinite(v) and v > 0

    def recent(raw):
        if not isinstance(raw, str):
            return False
        try:
            at = datetime.fromisoformat(raw.replace('Z', '+00:00'))
            return at.tzinfo is not None and 0 <= now - at.timestamp() <= 14 * 3600
        except (ValueError, OverflowError):
            return False

    for item in items:
        if not isinstance(item, dict):
            continue
        isin = item.get('isin')
        if (not isinstance(isin, str) or not valid_isin(isin) or isin in seen or
                (isinstance(item.get('listRow'), dict) and item['listRow'].get('excluded'))):
            continue
        seen.add(isin)
        p = by_id.get(isin, {})
        if isin in terminal_isins or confirmed_terminal(p, isin):
            continue
        # Missing input values are independent; don't re-read a proven KO or
        # ratio just because the current bid/ask pair has expired.
        missing = [label for key, label in
                   (('leverage','Hebel'), ('ko','KO-Schwelle'),
                    ('basisPrice','Basispreis'), ('ratio','Bv'))
                   if not positive(p.get(key))]
        if p.get('currency') not in ('EUR', 'CHF'):
            missing.append('Währung')
        q = p.get('quote') if isinstance(p.get('quote'), dict) else {}
        bid, ask = positive(q.get('bid')), positive(q.get('ask'))
        if not bid:
            missing.append('Geld')
        if not ask:
            missing.append('Brief')
        if bid and ask and q['bid'] > q['ask']:
            # Both sides need a new ORIGINAL pair; no arithmetic repair.
            missing.extend(('Geld', 'Brief'))
        # Quoted source time is a minimum requirement. If two provider side
        # clocks are supplied, both must independently be current.
        clocks = ('quoteAt',) + tuple(k for k in ('bidAt', 'askAt') if k in q)
        if not all(recent(q.get(k)) for k in clocks):
            missing.append('Anzeigezeit')
        needed = [name for name in DETAIL_FIELDS if name in missing]
        if needed:
            result.append({'isin': isin, 'missingFields': needed})
        if len(result) == 10:
            break
    return result

def deferred_ocr_memory_receipt(value):
    """A memory-deferral receipt is NOT a verified ten-row list."""
    return (isinstance(value,dict)
            and (value.get('stage') == 'waiting-memory'
                 or (value.get('stage') == 'read-failed'
                     and value.get('error') == 'MemoryError')))


def reusable_daily_items(items):
    """Validate a PREVIOUS synced ten-row list, never the new pending images."""
    from product_quotes import valid_isin
    if not isinstance(items,list) or len(items)!=10:
        return False
    ids=[]
    for item in items:
        if (not isinstance(item,dict) or not isinstance(item.get('isin'),str)
                or not valid_isin(item['isin']) or
                not isinstance(item.get('listRow'),dict)):
            return False
        ids.append(item['isin'])
    return len(set(ids))==10


OCR_IDENTITY_TOKEN = re.compile(r'\b(?:[A-Z]{2}[A-Z0-9]{9}[0-9]|DE[0OQ]{3}[A-Z0-9]{7})\b', re.I)


def canonical_ocr_identity(raw):
    """German OCR glyph rule only; preserve raw rows and valid DE000 identities."""
    from product_quotes import valid_isin
    value = raw.upper()
    if len(value) != 12:
        return None
    if valid_isin(value) and value.startswith('DE000'):
        return value
    if not re.fullmatch(r'DE[0OQ]{3}[A-Z0-9]{7}', value):
        return value if valid_isin(value) else None
    candidate = 'DE000' + value[-7:].replace('O', '0').replace('I', '1')
    return candidate if valid_isin(candidate) else None


# Only fixed anonymous machine codes leave the trusted upload boundary.
# Never log or echo screenshot data, OCR text, product identity or credentials.
UPLOAD_ERROR_CODES=frozenset((
    'LIST_SCHEMA', 'CAPTURE_TIME', 'IMAGE_FORMAT', 'IMAGE_SIZE',
    'APP_TEXT_INVALID', 'LOCAL_OCR_INVALID', 'DUPLICATE_IMAGE',
    'BATCH_CONFLICT', 'RATE_LIMIT', 'LIST_REJECTED',
))
def rejection_code(error):
    reason=str(error)
    if reason in ('Invalid list batch','Invalid list identity','One to four images required',
                  'Invalid image'):
        return 'LIST_SCHEMA'
    if reason=='Invalid capture time':return 'CAPTURE_TIME'
    if reason in ('PNG required','Invalid dimensions'):return 'IMAGE_FORMAT'
    if reason=='Image too large':return 'IMAGE_SIZE'
    if reason in ('Invalid app text','Invalid app rows','Invalid app row',
                  'App text changed during capture'):
        return 'APP_TEXT_INVALID'
    if reason in ('Invalid local OCR','Invalid local OCR identities',
                  'Invalid local OCR rows','Invalid local OCR text',
                  'OCR row outside permitted product layout','OCR product identity mismatch'):
        return 'LOCAL_OCR_INVALID'
    if reason=='Duplicate screenshots':return 'DUPLICATE_IMAGE'
    if reason=='Conflicting batch':return 'BATCH_CONFLICT'
    if reason=='Capture rate limit':return 'RATE_LIMIT'
    return 'LIST_REJECTED'

def _png_summary(encoded):
    """Keep only the header and digest while validating the captured bytes."""
    digest = hashlib.sha256()
    header = b''
    size = 0
    block = 65536  # Complete Base64 quartets.
    for start in range(0, len(encoded), block):
        part = encoded[start:start + block]
        # Hand over the entire tail on padding. The decoder must also see
        # any trailing data, even if it crosses a block boundary.
        if '=' in part:
            part = encoded[start:]
        raw = base64.b64decode(part, validate=True)
        if start == 0:
            header = raw[:24]
        digest.update(raw)
        size += len(raw)
        if '=' in part:
            break
    return header, size, digest.digest()


def non_evidentiary_footer_indices(images):
    """The fourth real cropped footer photo may be byte-identical to the third.
    It is retained for audit but NEVER counts as another image or OCR source.
    Called only for a server-validated, owner-session-bound four-image batch.
    """
    if len(images)!=4:return set()
    try:
        third=_png_summary(images[2]['png'])[2]
        fourth=_png_summary(images[3]['png'])[2]
    except (TypeError,ValueError,KeyError):
        return set()
    return {3} if third==fourth else set()

def validate(value, now):
    if not isinstance(value,dict) or set(value)!={'batchId','sessionId','images'}:
        raise ValueError('Invalid list batch')
    if any(not isinstance(value[k],str) or not re.fullmatch('[a-f0-9]{32}',value[k]) for k in ('batchId','sessionId')):
        raise ValueError('Invalid list identity')
    images=value['images']
    if not isinstance(images,list) or not 1<=len(images)<=4:raise ValueError('One to four images required')
    seen=set();previous=0;previous_digest=None
    for index,image in enumerate(images):
        if not isinstance(image,dict) or set(image) not in (
                {'at','png'}, {'at','png','appText'}, {'at','png','localOcr'}):
            raise ValueError('Invalid image')
        if 'appText' in image:
            text=image['appText']
            if not isinstance(text,dict) or set(text)!={'before','after'}:raise ValueError('Invalid app text')
            for readings in text.values():
                if not isinstance(readings,list) or not 1<=len(readings)<=10:raise ValueError('Invalid app rows')
                if any(not isinstance(row,str) or not 1<=len(row)<=800 or '\x00' in row for row in readings):raise ValueError('Invalid app row')
            if text['before']!=text['after']:raise ValueError('App text changed during capture')
        if 'localOcr' in image:
            # Two on-device passes of the same cropped PNG, not two issuers.
            from product_quotes import valid_isin
            local=image['localOcr']
            if not isinstance(local,dict) or set(local)!={'expectedIsins','passes'}:
                raise ValueError('Invalid local OCR')
            ids=local['expectedIsins']
            passes=local['passes']
            if (not isinstance(ids,list) or not 1<=len(ids)<=10
                    or any(type(v) is not str or not valid_isin(v) for v in ids)
                    or len(set(ids))!=len(ids)
                    or not isinstance(passes,list) or len(passes)!=2):
                raise ValueError('Invalid local OCR identities')
            for reading in passes:
                if not isinstance(reading,list) or len(reading)!=len(ids):
                    raise ValueError('Invalid local OCR rows')
                for row_index,row in enumerate(reading):
                    if type(row) is not str or not 1<=len(row)<=800:
                        raise ValueError('Invalid local OCR text')
                    line=row.lower()
                    if (not line.startswith(('sg gold','bnp gold'))
                            or not line.upper().endswith(('OTC EUR','OTC CHF'))
                            or any(word in line for word in (
                                'passwort','password','kontostand',
                                'portfolio','order bestätigen','stückzahl kaufen'))):
                        raise ValueError('OCR row outside permitted product layout')
                    found=[canonical_ocr_identity(m.group()) for m in OCR_IDENTITY_TOKEN.finditer(row)]
                    if found!=[ids[row_index]]:
                        raise ValueError('OCR product identity mismatch')
        try:stamp=datetime.fromisoformat(image['at'].replace('Z','+00:00'))
        except (ValueError,TypeError,KeyError,AttributeError):
            raise ValueError('Invalid capture time') from None
        if stamp.tzinfo is None or not now-86400<=stamp.timestamp()<=now+5 or stamp.timestamp()<previous:raise ValueError('Invalid capture time')
        prior_stamp=previous
        previous=stamp.timestamp()
        if not isinstance(image['png'],str) or len(image['png'])>2000000:raise ValueError('Image too large')
        header,size,digest=_png_summary(image['png'])
        if size<33 or header[:8]!=b'\x89PNG\r\n\x1a\n' or header[12:16]!=b'IHDR':raise ValueError('PNG required')
        w,h=struct.unpack('>II',header[16:24])
        if not 200<=w<=5000 or not 200<=h<=5000 or w*h>16000000:raise ValueError('Invalid dimensions')
        if digest in seen:
            # The owner-started fourth photograph can be a literal repeat of
            # the same verified Gold footer (no scrolling or order gesture).
            # Accept ONLY this final adjacent repeat and only at a strictly
            # later capture time; the recognition worker must discard every
            # evidentiary contribution from the repeated photo.
            if not (index==3 and digest==previous_digest and previous>prior_stamp):
                raise ValueError('Duplicate screenshots')
        else:seen.add(digest)
        previous_digest=digest
    return value

def init(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS bob_android_list_images (
        batch_id TEXT PRIMARY KEY, token_hash TEXT NOT NULL REFERENCES bob_android_diagnostic_devices(token_hash) ON DELETE CASCADE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(), payload JSONB NOT NULL)''')
    conn.execute("ALTER TABLE bob_android_list_images ADD COLUMN IF NOT EXISTS import_receipt JSONB")
    conn.execute("ALTER TABLE bob_android_list_images ADD COLUMN IF NOT EXISTS parsed_items JSONB")
    conn.execute("ALTER TABLE bob_android_list_images ADD COLUMN IF NOT EXISTS processing_at TIMESTAMPTZ")
    conn.execute("ALTER TABLE bob_android_list_images ADD COLUMN IF NOT EXISTS processing_attempts INTEGER NOT NULL DEFAULT 0")
    # Reproducible, bounded OCR work only; original image payload is unchanged.
    conn.execute("ALTER TABLE bob_android_list_images ADD COLUMN IF NOT EXISTS ocr_progress JSONB")

IMPORT_STAGES = frozenset(('waiting-memory','fetching','images-ready','reading','stored','synced','fetch-failed','read-failed','store-failed','superseded'))

def receipt(value, now):
    if not isinstance(value,dict) or set(value)!={'batchId','stage','count'}:
        raise ValueError('Invalid import receipt')
    if not isinstance(value['batchId'],str) or not re.fullmatch('[a-f0-9]{32}',value['batchId']):
        raise ValueError('Invalid batch')
    if value['stage'] not in IMPORT_STAGES or type(value['count']) is not int or not 0<=value['count']<=10:
        raise ValueError('Invalid import stage')
    return {**value,'at':datetime.fromtimestamp(now).astimezone().isoformat()}

def status(conn):
    if not conn.execute("SELECT to_regclass('bob_android_list_images')").fetchone()[0]:return []
    rows=conn.execute("""SELECT i.batch_id, i.created_at, i.import_receipt, i.processing_attempts, i.processing_at
        FROM bob_android_list_images i JOIN bob_android_diagnostic_devices d USING(token_hash)
        WHERE NOT d.revoked AND d.expires_at>now() AND i.created_at>now()-interval '24 hours'
        ORDER BY i.created_at DESC LIMIT 5""").fetchall()
    counts={}
    fallback=[]
    for row in rows:
        route=(row[2] or {}).get('recognitionRoute')
        fields=('appTextImages','phoneMlKitImages','serverOcrFallbackImages')
        optional=route.get('skippedUnneededImages',0) if isinstance(route,dict) else None
        if (isinstance(route,dict) and all(type(route.get(k)) is int and 0<=route[k]<=4 for k in fields)
                and type(optional) is int and 0<=optional<=4
                and 1<=sum(route[k] for k in fields)+optional<=4):
            app=route['appTextImages']; local=route['phoneMlKitImages']
            total=app+local+route['serverOcrFallbackImages']+optional
            counts[row[0]]=(total,app,local)
        else:fallback.append(row[0])
    if fallback:
        # Only legacy or incomplete receipts need their original image JSON.
        # Expand each selected payload once; never detoast all five recent PNG
        # documents repeatedly when the persisted bounded route already proves
        # the exact attachment counts.
        fallback_rows=conn.execute("""SELECT i.batch_id, count(*)::int,
            count(*) FILTER (WHERE image ? 'appText')::int,
            count(*) FILTER (WHERE image ? 'localOcr')::int
            FROM bob_android_list_images i
            JOIN bob_android_diagnostic_devices d USING(token_hash)
            CROSS JOIN LATERAL jsonb_array_elements(i.payload->'images') image
            WHERE i.batch_id=ANY(%s) AND NOT d.revoked AND d.expires_at>now()
            GROUP BY i.batch_id""",(fallback,)).fetchall()
        counts.update({row[0]:(row[1],row[2],row[3]) for row in fallback_rows})
    # Counts only: no PNG, OCR strings, coordinates or product/account values.
    # Presence is not parser acceptance or proof of a successful import.
    return [{'batchId':r[0],'uploadedAt':r[1].isoformat(),'imageCount':counts[r[0]][0],'import':r[2],'processingAttempts':r[3],'processingAt':r[4].isoformat() if r[4] else None,
             'recognitionAttachments':{'appTextImages':counts[r[0]][1],'localOcrImages':counts[r[0]][2],
                 'imageOnly':counts[r[0]][0]-counts[r[0]][1]-counts[r[0]][2]}} for r in rows if r[0] in counts]

def handle(conn,payload,now):
    # Original screenshots with verified parsed fields may carry unique venue
    # evidence. Never delete them just because another API request arrived.
    # The background retention worker removes only expired, truly obsolete
    # unparsed copies under the separate device/day/replacement safety gate.
    if payload['action']=='list-receipt':
        value=receipt(payload.get('value'),now)
        row=conn.execute('''UPDATE bob_android_list_images i SET import_receipt=CASE WHEN i.import_receipt->>'stage' IN ('synced','superseded')
            OR i.import_receipt->>'reason'='OCR_MEMORY_WAIT_EXHAUSTED' THEN i.import_receipt
            ELSE %s::jsonb || CASE WHEN i.import_receipt ? 'memoryDeferrals'
                THEN jsonb_build_object('memoryDeferrals',i.import_receipt->'memoryDeferrals') ELSE '{}'::jsonb END END
            FROM bob_android_diagnostic_devices d WHERE i.token_hash=d.token_hash AND i.batch_id=%s
            AND NOT d.revoked AND d.expires_at>now() RETURNING i.batch_id''',
            (json.dumps(value),value['batchId'])).fetchone()
        if not row:raise ValueError('Unknown batch')
        return {'ok':True}
    if payload['action']=='list-get':
        batch=payload.get('batchId')
        if batch=='current':
            row=conn.execute("""SELECT i.batch_id,i.payload,i.parsed_items,i.import_receipt FROM bob_android_list_images i
                JOIN bob_android_diagnostic_devices d USING(token_hash)
                WHERE NOT d.revoked AND d.expires_at>now() AND i.import_receipt->>'stage'='synced'
                AND i.parsed_items IS NOT NULL ORDER BY i.created_at DESC LIMIT 1""").fetchone()
        else:
            if not isinstance(batch,str) or not re.fullmatch('[a-f0-9]{32}',batch):raise ValueError('Invalid batch')
            row=conn.execute("""SELECT i.batch_id,i.payload,i.parsed_items,i.import_receipt FROM bob_android_list_images i
                JOIN bob_android_diagnostic_devices d USING(token_hash)
                WHERE i.batch_id=%s AND NOT d.revoked AND d.expires_at>now()""",(batch,)).fetchone()
        restored=__import__('android_image_readthrough').materialize(conn,row[0],row[1]) if row else None
        return {'ok':True,'batch':restored,'items':row[2] if row else None,'import':row[3] if row else None}
    digest=token_hash(payload.get('token'))
    device=conn.execute('SELECT token_hash FROM bob_android_diagnostic_devices WHERE token_hash=%s AND NOT revoked AND expires_at>now() FOR UPDATE',(digest,)).fetchone()
    if not device:raise PermissionError('Device not paired')
    if payload['action']=='list-details':
        value=payload.get('value')
        if not isinstance(value,dict) or set(value)!={'batchId','run'} or not isinstance(value['batchId'],str) or not re.fullmatch('[a-f0-9]{32}',value['batchId']):raise ValueError('Invalid detail batch')
        from android_observations import validate_event_fields
        validate_event_fields(value['run'])
        row=conn.execute("SELECT import_receipt, parsed_items, payload->'images'->-1->>'at' FROM bob_android_list_images WHERE batch_id=%s AND token_hash=%s",(value['batchId'],digest)).fetchone()
        if not row or not row[0] or row[0].get('stage') not in ('synced','superseded'):raise PermissionError('No owned imported list')
        run=value['run']
        candidates={x['isin'] for x in (row[1] or []) if not x.get('listRow',{}).get('excluded')}
        if not isinstance(run,dict) or not isinstance(run.get('isins'),list) or not run['isins'] or any(not isinstance(i,str) or i not in candidates for i in run['isins']):raise ValueError('Details outside imported list')
        # Store original observations, never turn receipt time into quote time.
        answer=__import__('android_observations').handle(conn,{'action':'save','run':run},
            original_list={'batchId':value['batchId'],'uploadedAt':row[2]} if len(row)>2 and row[2] else None)
        __import__('handset_entry_request').receipt(conn,digest,value['batchId'],run,now)
        return answer
    if payload['action']=='list-status':
        batch=payload.get('value',{}).get('batchId')
        if not isinstance(batch,str) or not re.fullmatch('[a-f0-9]{32}',batch):raise ValueError('Invalid batch')
        selected = payload.get('value', {}).get('refreshIsins')
        row = conn.execute("""SELECT import_receipt, parsed_items, created_at,
            CASE WHEN %s AND created_at < to_timestamp(%s)
                 THEN payload->'images'->-1->>'at' END
            FROM bob_android_list_images WHERE batch_id=%s AND token_hash=%s""",
            (selected is not None, now-14*3600, batch, digest)).fetchone()
        plan=[]
        refresh=[]
        reuse_batch=None
        reuse_plan=[]
        if row and row[0] and row[0].get('stage')=='synced':
            saved=conn.execute('SELECT payload FROM bob_paper_products WHERE id=1').fetchone()
            products=(saved[0] or {}).get('products',[]) if saved else []
            terminal_isins=reader_terminal_isins(conn,products,now)
            plan=detail_plan(row[1] or [],products,now,terminal_isins)
            if selected is not None:
                if row[2] is None or row[2].timestamp() > now:
                    raise ValueError('Invalid list time for targeted refresh')
                if now - row[2].timestamp() > 14 * 3600:
                    original = row[3]
                    current = (saved[0] or {}).get('listUploadedAt') if saved else None
                    from android_observations import timestamp
                    if not original or not current or timestamp(original) != timestamp(current):
                        raise ValueError('Saved list revision no longer current for targeted refresh')
                refresh=refresh_plan(row[1] or [],products,selected,terminal_isins)
        # A native OCR attempt may remain waiting-memory or fail exactly
        # with MemoryError on the 512-MiB server. These states prove that
        # this NEW batch was NOT verified. Never weaken the cgroup guard.
        # Only offer a PREVIOUS,
        # device-owned, already-synced list from the SAME Zurich calendar day
        # (at most fourteen hours old), for read-only detail refreshing.
        # The new images and their truthful waiting-memory receipt are kept.
        if (row and deferred_ocr_memory_receipt(row[0])
                and row[2] is not None and 10 <= now-row[2].timestamp() <= 3*3600):
            previous=conn.execute("""
                SELECT batch_id, parsed_items FROM bob_android_list_images
                WHERE token_hash=%s AND batch_id<>%s
                  AND import_receipt->>'stage'='synced'
                  AND parsed_items IS NOT NULL
                  AND jsonb_array_length(parsed_items)=10
                  AND created_at>now()-interval '14 hours'
                  AND (created_at AT TIME ZONE 'Europe/Zurich')::date =
                      (now() AT TIME ZONE 'Europe/Zurich')::date
                ORDER BY created_at DESC LIMIT 1""",(digest,batch)).fetchone()
            if previous and reusable_daily_items(previous[1]):
                saved=conn.execute('SELECT payload FROM bob_paper_products WHERE id=1').fetchone()
                products=(saved[0] or {}).get('products',[]) if saved else []
                reuse_plan=detail_plan(previous[1],products,now,reader_terminal_isins(conn,products,now))
                if reuse_plan:
                    reuse_batch=previous[0]
        return {'ok':True,'batchId':batch,'import':row[0] if row else None,
                'detailIsins':[x['isin'] for x in plan],'detailPlan':plan,
                'refreshPlan':refresh,'refreshIsins':[x['isin'] for x in refresh],
                'existingListBatchId':reuse_batch,
                'existingDetailIsins':[x['isin'] for x in reuse_plan],
                'existingDetailPlan':reuse_plan}
    value=validate(payload.get('value'),now)
    row=conn.execute('SELECT state FROM bob_android_remote WHERE token_hash=%s FOR UPDATE',(digest,)).fetchone()
    state=row[0] if row else {}
    if state.get('sessionId')!=value['sessionId'] or not state.get('active') or state.get('expiresAt',0)<=now or now-state.get('seenAt',0)>30:
        raise PermissionError('No active handset session')
    old=conn.execute('SELECT token_hash,payload FROM bob_android_list_images WHERE batch_id=%s',(value['batchId'],)).fetchone()
    if old:
        if old[0]!=digest or old[1]['images']!=value['images']:raise ValueError('Conflicting batch')
    else:
        count=conn.execute("SELECT count(*) FROM bob_android_list_images WHERE token_hash=%s AND created_at>now()-interval '1 hour'",(digest,)).fetchone()[0]
        if count>=12:raise ValueError('Capture rate limit')
        conn.execute('INSERT INTO bob_android_list_images(batch_id,token_hash,payload) VALUES(%s,%s,%s::jsonb)',(value['batchId'],digest,json.dumps(value)))
    return {'ok':True,'batchId':value['batchId']}
