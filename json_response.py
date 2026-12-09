"""Bounded JSON serialization and optional HTTP compression, without caching."""
from contextlib import contextmanager
import gzip
import io
import json
import re
from tempfile import SpooledTemporaryFile

BUFFER_BYTES = 64 * 1024
SPOOL_BYTES = 256 * 1024
MIN_GZIP_BYTES = 1024


@contextmanager
def encoded_response(payload):
    # Serialize before sending headers so failures cannot produce a partial 200.
    # Small responses stay in memory; larger ones use an automatically removed
    # anonymous temporary file. No response or credential is logged or retained.
    with SpooledTemporaryFile(max_size=SPOOL_BYTES, mode='w+b') as stream:
        pending = []
        size = 0
        for token in json.JSONEncoder(separators=(',', ':')).iterencode(payload):
            # ensure_ascii=True matches the existing wire format exactly.
            for offset in range(0, len(token), BUFFER_BYTES):
                piece = token[offset:offset + BUFFER_BYTES]
                pending.append(piece)
                size += len(piece)
                if size >= BUFFER_BYTES:
                    stream.write(''.join(pending).encode('utf-8'))
                    pending.clear()
                    size = 0
        if pending:
            stream.write(''.join(pending).encode('utf-8'))
        length = stream.tell()
        stream.seek(0)
        yield stream, length


def accepts_gzip(value):
    """Honor explicit gzip exclusions, including when a wildcard is present."""
    if not isinstance(value, str):
        return False
    qualities = {}
    for entry in value.split(','):
        parts = [part.strip() for part in entry.split(';')]
        coding = parts[0].lower()
        if coding not in ('gzip', '*'):
            continue
        quality = 1.0
        if len(parts) != 1:
            key, _, raw = parts[1].partition('=')
            if (len(parts) != 2 or key.strip().lower() != 'q'
                    or not re.fullmatch(r'(?:0(?:\.[0-9]{0,3})?|1(?:\.0{0,3})?)', raw.strip())):
                quality = 0.0
            else:
                quality = float(raw.strip())
        # Ambiguous duplicate entries never override a refusal.
        qualities[coding] = min(qualities.get(coding, 1.0), quality)
    return qualities.get('gzip', qualities.get('*', 0.0)) > 0


@contextmanager
def http_response(payload, *, gzip_accepted=False):
    """Finish serialization/compression before headers; keep the smaller body."""
    with encoded_response(payload) as (plain, plain_length):
        if not gzip_accepted or plain_length < MIN_GZIP_BYTES:
            yield plain, plain_length, None
            return
        with SpooledTemporaryFile(max_size=SPOOL_BYTES, mode='w+b') as packed:
            # Low compression level bounds CPU cost on the live read path.
            with gzip.GzipFile(fileobj=packed, mode='wb', compresslevel=1, mtime=0) as encoder:
                while chunk := plain.read(BUFFER_BYTES):
                    encoder.write(chunk)
            packed_length = packed.tell()
            if packed_length < plain_length:
                packed.seek(0)
                yield packed, packed_length, 'gzip'
            else:
                plain.seek(0)
                yield plain, plain_length, None


def read_http_body(response, max_bytes):
    """Bound both wire bytes and expanded bytes; reject damaged/unknown coding."""
    encoding = response.headers.get('Content-Encoding', 'identity').strip().lower()
    if encoding not in ('identity', 'gzip'):
        raise ValueError('Unsupported private report encoding')
    wire_limit = max_bytes + (4096 if encoding == 'gzip' else 0)
    raw = response.read(wire_limit + 1)
    if len(raw) > wire_limit:
        raise ValueError('Private audit too large')
    if encoding == 'gzip':
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as decoded:
            raw = decoded.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError('Private audit too large')
    return raw
