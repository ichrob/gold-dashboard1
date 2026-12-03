"""Build a fixed synthetic Android parity fixture from the audited offline bundle."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from zipfile import ZipFile

LAB = Path(__file__).resolve().parent
ROOT = LAB.parent
sys.path.insert(0, str(ROOT))
import gold_research_offline_bundle as bundle
import gold_research_offline_core as core
import gold_research_center as center
from test_gold_intraday_research import bars


def prepare():
    generated = LAB / "build/generated/research"
    python = generated / "python"
    assets = generated / "assets"
    python.mkdir(parents=True, exist_ok=True)
    assets.mkdir(parents=True, exist_ok=True)
    archive_path = generated / "research.zip"
    manifest = bundle.build(archive_path, ROOT)
    with ZipFile(archive_path) as archive:
        if set(archive.namelist()) != set(bundle.MODULES) | {"manifest.json"}:
            raise ValueError("unexpected bundle contents")
        for name in bundle.MODULES:
            data = archive.read(name)
            if hashlib.sha256(data).hexdigest() != manifest["modules"][name]:
                raise ValueError("source digest mismatch")
            (python / name).write_bytes(data)
    if set(p.name for p in python.iterdir()) != set(bundle.MODULES):
        raise ValueError("unexpected generated source files")
    now = datetime(2026, 12, 2, 19, 15, tzinfo=timezone.utc)
    raw = bars(2400)
    payload = {"raw": raw, "previous": None, "now": now.isoformat()}
    (assets / "fixture.json").write_bytes(center.canonical(payload))
    result = core.compute(raw, None, now=now)
    (assets / "expected.json").write_bytes(center.canonical(result))
    (assets / "manifest.json").write_text(json.dumps(manifest, sort_keys=True),
                                          encoding="utf-8")


if __name__ == "__main__":
    prepare()
