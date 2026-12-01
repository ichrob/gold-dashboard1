"""Offline archive rotation estimate; never uploads, deletes or authorizes removal."""
import argparse
import gzip
import json
from pathlib import Path
import re
import shutil
import tempfile

import archive_rotation_recipe as recipes
import drive_archive_encryption as sealing
import evidence_archive as archive


def preview(old_path, new_path, old_sha, new_sha, old_id, new_id, scratch):
    """Use only already authenticated plaintext ZIPs in an authorized local workspace.

    Inputs must come from independently verified archive receipts. This is a
    local reconstruction proof, not a remote restore or a deletion authorization.
    """
    old, new, scratch = Path(old_path), Path(new_path), Path(scratch)
    if old.resolve() == new.resolve() or old_id == new_id:
        raise ValueError("Distinct archive identities required")
    if any(not re.fullmatch(r"[A-Za-z0-9_-]{10,200}", x) for x in (old_id, new_id)):
        raise ValueError("Invalid archive identity")
    if any(not re.fullmatch(r"[0-9a-f]{64}", x) for x in (old_sha, new_sha)):
        raise ValueError("Expected independent SHA-256 required")
    old_size, new_size = old.stat().st_size, new.stat().st_size
    if not all(0 < n <= min(archive.MAX_BYTES, sealing.MAX_PLAINTEXT_BYTES)
               for n in (old_size, new_size)):
        raise ValueError("Archive outside byte budget")
    result = dict(status="not-evaluated", deletionPermitted=False,
                  physicalBytesFreed=0, localReconstructionVerified=False,
                  remoteRestoreVerified=False,
                  estimatedOldCiphertextBytes=old_size + sealing.OVERHEAD)
    if archive.digest(old) != old_sha or archive.digest(new) != new_sha:
        raise ValueError("Archive receipt hash mismatch")
    # One reconstruction at a time; no temporary output in the source folder.
    if shutil.disk_usage(scratch).free < old_size + 64 * 1024**2:
        return dict(result, status="scratch-insufficient")
    with tempfile.TemporaryDirectory(dir=scratch) as work:
        recipe = recipes.verified_recipe(old, old_sha, new, new_sha, work)
        if recipe is None:
            return dict(result, status="not-reconstructable-within-recipe-budget")
        recipe.update(baseDriveFileId=new_id, originalDriveFileId=old_id)
        packed = gzip.compress(json.dumps(recipe, separators=(",", ":")).encode(), mtime=0)
        recipe_bytes = len(packed) + sealing.OVERHEAD
        # Revalidate originals after calculation; no durable plaintext recipe.
        if archive.digest(old) != old_sha or archive.digest(new) != new_sha:
            raise ValueError("Archive changed during preview")
        net = result["estimatedOldCiphertextBytes"] - recipe_bytes
        return dict(result, status="candidate" if net > 0 else "no-storage-gain",
                    localReconstructionVerified=True,
                    estimatedRecipeCiphertextBytes=recipe_bytes,
                    estimatedNetBytes=max(0, net))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("old", "new", "old-sha", "new-sha", "old-id", "new-id", "scratch"):
        p.add_argument("--" + name, required=True)
    p.add_argument("--method", choices=("row", "zip-range"), default="row")
    a = p.parse_args()
    if a.method == "zip-range":
        if a.old_id == a.new_id or any(not re.fullmatch(r"[A-Za-z0-9_-]{10,200}", x) for x in (a.old_id, a.new_id)):
            p.error("Distinct archive identities required")
        from archive_zip_range_preview import preview as zip_preview
        result = zip_preview(a.old, a.new, a.old_sha, a.new_sha, a.scratch)
    else:
        result = preview(a.old, a.new, a.old_sha, a.new_sha,
                         a.old_id, a.new_id, a.scratch)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
