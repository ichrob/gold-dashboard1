"""Bounded HTTPS handoff client for the external archive assembler.

Not connected to a production endpoint. A dedicated, short-lived archive
grant and manifest hash must be provisioned via an authenticated control
channel. No database credentials, source deletion, or automatic retries.
"""
from contextlib import ExitStack
import hashlib
import http.client
import re
import shutil
import ssl
import tempfile
import time
import zipfile
from pathlib import Path

import external_archive_assembler as assembly

HOST = 'bob-push-service.onrender.com'
PREFIX = '/archive-handoff/v1/'
MAX_PILOT = 16 * 1024 * 1024
MAX_SEGMENTS = 64
MAX_SECONDS = 300
BLOCK = 1024 * 1024


def _job_id(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{32}', value):
        raise ValueError('Invalid archive job')
    return value


class HTTPSParts:
    """Fixed TLS destination, no redirects, no query/path supplied by users."""

    def __init__(self, job_id, grant, *, expires_at):
        self.job_id = _job_id(job_id)
        if not isinstance(grant, str) or not re.fullmatch(r'[A-Za-z0-9_-]{43,128}', grant):
            raise ValueError('Invalid dedicated archive grant')
        if type(expires_at) is not int or not time.time() < expires_at <= time.time() + MAX_SECONDS:
            raise ValueError('Invalid grant expiry')
        self._grant = grant
        self._expiry = expires_at

    def _request(self, suffix, limit, *, exact=False):
        remaining = self._expiry - time.time()
        if remaining <= 0:
            raise TimeoutError('Archive grant expired')
        conn = http.client.HTTPSConnection(HOST, timeout=min(10, remaining),
                                            context=ssl.create_default_context())
        try:
            conn.request('GET', PREFIX + self.job_id + suffix,
                         headers={'Authorization': 'Bearer ' + self._grant,
                                  'Accept': 'application/octet-stream',
                                  'Accept-Encoding': 'identity',
                                  'Cache-Control': 'no-store'})
            reply = conn.getresponse()
            length = reply.getheader('Content-Length', '')
            if (reply.status != 200 or not length.isascii() or not length.isdecimal()
                    or len(length) > 9 or int(length) > limit
                    or (exact and int(length) != limit)
                    or reply.getheader('Transfer-Encoding') is not None
                    or reply.getheader('Content-Encoding', 'identity') != 'identity'
                    or reply.getheader('Content-Type') != 'application/octet-stream'):
                raise ValueError('Archive response rejected')
            data = bytearray()
            while len(data) < int(length):
                if time.time() >= self._expiry:
                    raise TimeoutError('Archive grant expired')
                block = reply.read1(min(64 * 1024, int(length) - len(data)))
                if not block:
                    raise ValueError('Incomplete archive response')
                data.extend(block)
            if time.time() >= self._expiry:
                raise TimeoutError('Archive grant expired')
            return bytes(data)
        finally:
            conn.close()

    def manifest(self):
        return self._request('/manifest', assembly.MAX_MANIFEST)

    def part(self, index, offset, length):
        if (type(index) is not int or not 0 <= index < MAX_SEGMENTS
                or type(offset) is not int or not 0 <= offset < assembly.SEGMENT_BYTES
                or type(length) is not int or not 0 < length <= BLOCK
                or offset + length > assembly.SEGMENT_BYTES):
            raise ValueError('Invalid archive part')
        return self._request(f'/segment/{index}/{offset}/{length}', length, exact=True)


def _previous_segments(stack, previous):
    """Load the directory of a previous local pilot. The new manifest pins every reused byte."""
    if previous is None:
        return None, {}
    stream = stack.enter_context(assembly._open_regular(previous))
    stream.seek(0, 2)
    if stream.tell() > MAX_PILOT + assembly.MAX_MANIFEST + 1024 * 1024:
        raise ValueError('Previous pilot exceeds size limit')
    stream.seek(0)
    archive = stack.enter_context(zipfile.ZipFile(stream))
    names = archive.namelist()
    if (len(names) > MAX_SEGMENTS + 1 or len(names) != len(set(names))
            or archive.getinfo('manifest.json').file_size > assembly.MAX_MANIFEST):
        raise ValueError('Invalid previous pilot directory')
    raw = archive.read('manifest.json')
    manifest = assembly._manifest(raw, hashlib.sha256(raw).hexdigest())
    return archive, {item['sha256']: item['file'] for item in manifest['tables']}


def receive(parts, expected_manifest_sha256, destination, *, previous_archive=None):
    """Receive one explicitly granted pilot into a private temporary directory."""
    destination = Path(destination)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    raw = parts.manifest()
    if not isinstance(raw, bytes) or not 0 < len(raw) <= assembly.MAX_MANIFEST:
        raise ValueError('Invalid manifest size')
    m = assembly._manifest(raw, expected_manifest_sha256)
    total = sum(x['bytes'] for x in m['tables'])
    if total > MAX_PILOT or len(m['tables']) > MAX_SEGMENTS:
        raise ValueError('Pilot limit exceeded')
    if shutil.disk_usage(destination.parent).free < 2 * total + 16 * 1024 * 1024:
        raise ValueError('Insufficient local staging space')
    with ExitStack() as stack, tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        previous, members = _previous_segments(stack, previous_archive)
        reused = 0
        fetched_bytes = 0
        stage = Path(tmp)
        (stage / 'manifest.json').write_bytes(raw)
        for i, item in enumerate(m['tables']):
            member = members.get(item['sha256'])
            if member is not None:
                if previous.getinfo(member).file_size != item['bytes']:
                    raise ValueError('Previous segment length mismatch')
                with previous.open(member) as source, (stage / item['file']).open('xb') as out:
                    assembly._copy_checked(source, out, item)
                reused += 1
                continue
            with (stage / item['file']).open('xb') as out:
                for offset in range(0, item['bytes'], BLOCK):
                    n = min(BLOCK, item['bytes'] - offset)
                    block = parts.part(i, offset, n)
                    if not isinstance(block, bytes) or len(block) != n:
                        raise ValueError('Incomplete archive block')
                    out.write(block)
                    fetched_bytes += n
            with (stage / item['file']).open('rb') as src:
                assembly._copy_checked(src, None, item)
        receipt = assembly.assemble(stage, destination, expected_manifest_sha256)
        return dict(receipt, reusedSegments=reused, fetchedSegmentBytes=fetched_bytes)
