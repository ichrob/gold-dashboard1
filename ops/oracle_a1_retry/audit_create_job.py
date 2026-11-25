"""Read the existing Zurich CreateJob audit events from the incident on 22 Nov 2026."""
import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from cloudshell_preflight import CliUnavailable, call


def obj(value):
    return value if isinstance(value, dict) else {}


def summarize(events, principal):
    if not isinstance(events, list):
        raise ValueError('invalid event list')
    result = []
    for event in events:
        data = obj(obj(event).get('data'))
        req = obj(data.get('request'))
        if (data.get('event-name') != 'CreateJob' or req.get('action') != 'POST'
                or req.get('path') != '/20180917/jobs'):
            continue
        when = datetime.fromisoformat(event['event-time'].replace('Z', '+00:00'))
        if when.utcoffset() is None:
            raise ValueError('missing timezone')
        when = when.astimezone(timezone.utc)
        if not '2026-11-22T12:45' <= when.isoformat()[:16] < '2026-11-22T14:45':
            continue
        identity = obj(data.get('identity')).get('principal-id')
        response = obj(data.get('response'))
        http = str(response.get('status'))
        rid = req.get('id')
        result.append({
            'utc': when.isoformat(), 'http': http if re.fullmatch(r'[1-5]\d\d', http) else None,
            'principal_matches': identity == principal if identity and principal else None,
            'request_id': rid if isinstance(rid, str) and re.fullmatch(r'[\w./:-]{1,256}', rid, re.ASCII) else None
        })
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--compartment', help='BobOCR compartment OCID')
    group.add_argument('--file', type=Path, help='existing OCI CLI ListEvents JSON export')
    parser.add_argument('--principal', help='expected API user OCID for local comparison')
    args = parser.parse_args()
    try:
        if args.file:
            raw = args.file.read_text(encoding='utf-8')
        else:
            if not re.fullmatch(r'ocid1\.compartment\.oc1\.[.a-z0-9]+', args.compartment):
                parser.error('invalid compartment OCID')
            raw = call('audit', 'event', 'list', '--compartment-id', args.compartment,
                       '--start-time', '2026-11-22T12:45:00Z', '--end-time', '2026-11-22T14:45:00Z',
                       '--all', '--output', 'json')
        events = summarize(obj(json.loads(raw)).get('data'), args.principal)
    except CliUnavailable as exc:
        print('AUDIT_UNAVAILABLE=' + str(exc))
        return 3
    except (ValueError, KeyError, AttributeError, OSError, TypeError):
        print('AUDIT_INPUT_UNREADABLE')
        return 3
    print(json.dumps({'result': 'EVENTS_FOUND' if events else 'NO_MATCH_IN_SCOPE', 'events': events}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
