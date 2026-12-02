"""Deterministic source bundle for an embedded Python research runtime.

Build-time only. The allowlist contains no server, transport, database or
device credentials. It does not install or launch a runtime on the phone.
"""
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_STORED

MODULES = (
    "gold_context_research.py",
    "gold_indicator_research.py",
    "gold_intraday_research.py",
    "gold_opportunity_research.py",
    "gold_paired_structure_research.py",
    "gold_product_research.py",
    "gold_research_center.py",
    "gold_research_forward.py",
    "gold_research_offline_core.py",
    "gold_research_validation.py",
)
ENTRY = "gold_research_offline_core.compute"


def build(output, root=None):
    root = Path(root) if root is not None else Path(__file__).resolve().parent
    sources = {name: (root / name).read_bytes() for name in MODULES}
    manifest = {
        "schemaVersion": 1,
        "entry": ENTRY,
        "modules": {name: hashlib.sha256(data).hexdigest()
                    for name, data in sources.items()},
    }
    sources["manifest.json"] = json.dumps(
        manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")

    with ZipFile(output, "w", compression=ZIP_STORED) as archive:
        for name, data in sorted(sources.items()):
            info = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data, compress_type=ZIP_STORED)
    return manifest


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.output)
