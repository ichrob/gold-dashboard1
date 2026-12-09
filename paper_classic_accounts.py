"""Identity and one-time private handoff import for the eight active classic papers."""
import hashlib
import json
import math
import sqlite3
import zipfile
from datetime import datetime

import paper_portfolios as portfolios

REPEAT_PROFILES = ('trend800nov','normal1000nov','ema3000nov','noema5000nov')
CONTINUATION_PROFILES = ('trend1000dec','normal1000dec','early1000dec','early5m1000nov')
ACTIVE_PROFILES = REPEAT_PROFILES + CONTINUATION_PROFILES
SOURCE_SHA256 = '7cb96b1e06beaa53dce3a76d7239c8533cf5c8ded7cd0cc534a1efb9d6198f1d'
MAX_HANDOFF_BYTES = 64 * 1024 * 1024


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False)


def _copy_fields(line):
    """Decode PostgreSQL text COPY fields without accepting commands or SQL."""
    values=[]
    for raw in line.rstrip(b'\n').split(b'\t'):
        if raw == b'\\N':
            values.append(None); continue
        out=bytearray(); i=0
        escapes={ord('b'):8,ord('f'):12,ord('n'):10,ord('r'):13,ord('t'):9,ord('v'):11,ord('\\'):92}
        while i<len(raw):
            if raw[i]!=92:
                out.append(raw[i]); i+=1; continue
            i+=1
            if i>=len(raw): raise ValueError('invalid COPY escape')
            if raw[i] in escapes:
                out.append(escapes[raw[i]]); i+=1; continue
            if 48<=raw[i]<=55:
                digits=raw[i:i+3]; used=1
                while used<len(digits) and 48<=digits[used]<=55: used+=1
                out.append(int(digits[:used],8)); i+=used; continue
            out.append(raw[i]); i+=1
        values.append(out.decode('utf-8'))
    return values


def _clock(value):
    if value is None: return None
    return datetime.fromisoformat(value.replace('Z','+00:00')).timestamp()


def _table_rows(archive, items):
    rows=[]
    for item in sorted(items,key=lambda x:x['segment']):
        name=item['file']; info=archive.getinfo(name)
        if info.file_size!=item['bytes'] or info.file_size>16*1024*1024:
            raise ValueError('invalid handoff segment size')
        raw=archive.read(name)
        if hashlib.sha256(raw).hexdigest()!=item['sha256'] or raw.count(b'\n')!=item['rows']:
            raise ValueError('handoff segment digest mismatch')
        columns=[x[0] for x in item['columns']]
        for line in raw.splitlines(keepends=True):
            values=_copy_fields(line)
            if len(values)!=len(columns): raise ValueError('invalid handoff row')
            rows.append(dict(zip(columns,values)))
    return rows


def _payload(row):
    value=json.loads(row['payload'])
    if not isinstance(value,dict): raise ValueError('invalid handoff payload')
    return value


def _validate_profile(profile, grouped, archive):
    names=portfolios.names(profile)
    expected=set(names.values())
    if set(grouped)!=expected: raise ValueError('incomplete continuation profile')
    control_rows=_table_rows(archive,grouped[names['bob_paper_control']])
    case_rows=_table_rows(archive,grouped[names['bob_paper_cases']])
    day_rows=_table_rows(archive,grouped[names['bob_paper_days']])
    if len(control_rows)!=1 or control_rows[0].get('id')!='1': raise ValueError('invalid continuation control')
    control=_payload(control_rows[0]); policy=portfolios.POLICIES[profile]
    money=('initialCapital','cash','equity','dayOpeningEquity','dayProfit','totalProfit','realizedProfit')
    if (control.get('portfolio')!=profile or control.get('enabled') is not True
            or control.get('status')=='completed' or control.get('activeCase')
            or control.get('campaign')!=policy['campaign_id']
            or control.get('endAt')!=policy['campaign_end']
            or control.get('initialCapital')!=policy['initial_capital_eur']
            or any(type(control.get(k)) not in (int,float) or not math.isfinite(control[k]) for k in money)):
        raise ValueError('continuation identity mismatch')
    cases=[]
    for row in case_rows:
        value=_payload(row)
        if not row.get('id') or value.get('id')!=row['id'] or row.get('closed_at') is None:
            raise ValueError('continuation case mismatch')
        cases.append((row['id'],row['day'],_clock(row['started_at']),_clock(row['closed_at']),canonical(value)))
    days=[]
    for row in day_rows:
        value=_payload(row)
        if not row.get('day'): raise ValueError('continuation day mismatch')
        days.append((row['day'],canonical(value)))
    return (canonical(control),cases,days,{key:hashlib.sha256(b''.join(archive.read(x['file']) for x in grouped[value])).hexdigest() for key,value in names.items()})


def import_handoff(db, path):
    """Atomically install only the four eligible continuations; identical rerun is a no-op."""
    path_size=path.stat().st_size
    if not 0<path_size<=MAX_HANDOFF_BYTES: raise ValueError('invalid handoff size')
    file_sha=hashlib.sha256()
    with path.open('rb') as source:
        for block in iter(lambda:source.read(1024*1024),b''): file_sha.update(block)
    if file_sha.hexdigest()!=SOURCE_SHA256: raise ValueError('wrong verified handoff file')
    with zipfile.ZipFile(path) as archive:
        if len(archive.namelist())!=len(set(archive.namelist())) or archive.getinfo('manifest.json').file_size>2*1024*1024:
            raise ValueError('invalid handoff archive')
        manifest_raw=archive.read('manifest.json'); manifest=json.loads(manifest_raw)
        source_sha=manifest.get('sourceSha256')
        if (manifest.get('version')!='bob-paper-handoff-v1'
                or type(source_sha) is not str or len(source_sha)!=64 or any(c not in '0123456789abcdef' for c in source_sha)
                or tuple(manifest.get('profiles',()))!=tuple(sorted(ACTIVE_PROFILES))):
            raise ValueError('wrong continuation handoff')
        grouped={p:{} for p in CONTINUATION_PROFILES}
        allowed={table:(p,table) for p in CONTINUATION_PROFILES for table in portfolios.names(p).values()}
        segments={}
        for item in manifest.get('tables',()):
            table=item.get('name')
            if table not in allowed: continue
            if item.get('segment')!=segments.get(table,0): raise ValueError('non-contiguous handoff segments')
            segments[table]=item['segment']+1
            p,_=allowed[table]; grouped[p].setdefault(table,[]).append(item)
        prepared={p:_validate_profile(p,grouped[p],archive) for p in CONTINUATION_PROFILES}
        manifest_sha=hashlib.sha256(manifest_raw).hexdigest()
    db.execute('CREATE TABLE IF NOT EXISTS continuation_import(profile TEXT PRIMARY KEY, source_sha TEXT NOT NULL, manifest_sha TEXT NOT NULL, segment_sha TEXT NOT NULL)')
    existing=dict(db.execute('SELECT profile,source_sha||":"||manifest_sha||":"||segment_sha FROM continuation_import'))
    for profile,(control,cases,days,digests) in prepared.items():
        fingerprint=hashlib.sha256(canonical(digests).encode()).hexdigest()
        identity=SOURCE_SHA256+':'+manifest_sha+':'+fingerprint
        if profile in existing:
            if existing[profile]!=identity: raise ValueError('conflicting continuation import')
            continue
        names=portfolios.names(profile)
        for table in names.values():
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone() is None:
                raise ValueError('continuation table not prepared')
        if db.execute(f"SELECT COUNT(*) FROM {names['bob_paper_control']}").fetchone()[0] or db.execute(f"SELECT COUNT(*) FROM {names['bob_paper_cases']}").fetchone()[0] or db.execute(f"SELECT COUNT(*) FROM {names['bob_paper_days']}").fetchone()[0]:
            raise ValueError('continuation target not empty')
        db.execute(f"INSERT INTO {names['bob_paper_control']} VALUES(1,?)",(control,))
        db.executemany(f"INSERT INTO {names['bob_paper_cases']} VALUES(?,?,?,?,?)",cases)
        db.executemany(f"INSERT INTO {names['bob_paper_days']} VALUES(?,?)",days)
        db.execute('INSERT INTO continuation_import VALUES(?,?,?,?)',(profile,SOURCE_SHA256,manifest_sha,fingerprint))
    return tuple(CONTINUATION_PROFILES)


def assert_ready(db):
    imported={x[0] for x in db.execute('SELECT profile FROM continuation_import')} if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='continuation_import'").fetchone() else set()
    if imported!=set(CONTINUATION_PROFILES): raise RuntimeError('four continuation profiles not imported')
    for profile in CONTINUATION_PROFILES:
        table=portfolios.names(profile)['bob_paper_control']
        row=db.execute(f'SELECT payload FROM {table} WHERE id=1').fetchone()
        if not row: raise RuntimeError('continuation control missing')
        value=json.loads(row[0]); policy=portfolios.POLICIES[profile]
        if value.get('portfolio')!=profile or value.get('campaign')!=policy['campaign_id'] or value.get('endAt')!=policy['campaign_end']:
            raise RuntimeError('continuation identity changed')
