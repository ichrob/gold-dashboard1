"""Explicit, non-deleting migration preparation for verified legacy ZIP pairs.

This is not a scheduler or deletion authorization. Invoke only under the
existing archive coordination lock, with a durable reservation callback.
The original and the protected base remain untouched. A separate production
restore and deletion decision is required.
"""
import gzip
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

import archive_rotation as rotation
import archive_rotation_recipe as recipes
import drive_archive_encryption as sealing
import evidence_archive as archive
from archive_upload_recovery import _verified_metadata

_ID = re.compile(r"[A-Za-z0-9_-]{10,200}\Z")
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_STAMP = re.compile(r"\d{8}T\d{6}Z\Z")
_FIELDS = "id,name,parents,shared,trashed,size,sha256Checksum,appProperties,version"
_RECEIPT_LIMIT = 64 * 1024


def _selector(proof):
    if not isinstance(proof, dict) or set(proof) != {
            "stamp", "archiveId", "receiptId", "sha256"}:
        raise ValueError("Explicit original receipt selection required")
    for key, pattern in (("stamp", _STAMP), ("archiveId", _ID),
                         ("receiptId", _ID), ("sha256", _SHA)):
        if not isinstance(proof[key], str) or not pattern.fullmatch(proof[key]):
            raise ValueError("Invalid legacy selection")
    if proof["archiveId"] == proof["receiptId"]:
        raise ValueError("Archive and receipt must differ")


def _metadata(drive, file_id):
    return drive.api.files().get(fileId=file_id, fields=_FIELDS).execute()


def _identity(drive, file_id, name, maximum):
    info = _metadata(drive, file_id)
    size = int(info["size"])
    if not 0 < size <= maximum or not str(info.get("version", "")).isdigit():
        raise ValueError("Invalid bounded object identity")
    digest = _verified_metadata(info, drive, file_id, name, size)
    return digest, size, info["version"]


def _download(drive, file_id, identity, destination):
    digest, size, _ = identity
    drive.download(file_id, destination, max_bytes=size)
    if destination.stat().st_size != size or archive.digest(destination) != digest:
        raise ValueError("Remote legacy object mismatch")


def _receipt(drive, proof, root, label):
    _selector(proof)
    name = "bob-evidence-" + proof["stamp"] + "-verified.json"
    identity = _identity(drive, proof["receiptId"], name, _RECEIPT_LIMIT)
    path = root / (label + "-receipt.json")
    _download(drive, proof["receiptId"], identity, path)
    receipt = json.loads(path.read_bytes())
    if (receipt.get("archiveSha256") != proof["sha256"]
            or receipt.get("driveFileId") != proof["archiveId"]
            or receipt.get("driveFolderId") != drive.folder_id
            or receipt.get("version") != archive.VERSION
            or receipt.get("scope") != rotation.SCOPE
            or receipt.get("restoreIsolation") != "separate-database-instance"
            or receipt.get("restoreVerified") is not True
            or receipt.get("remoteDownloadVerified") is not True
            or receipt.get("evidenceDeleted") is not False
            or receipt.get("deletionPermitted") is not False
            or receipt.get("encryptionVersion") is not None):
        raise ValueError("Original legacy receipt not independently supported")
    return identity


def _zip_identity(drive, proof):
    name = "bob-evidence-" + proof["stamp"] + ".zip"
    identity = _identity(drive, proof["archiveId"], name, archive.MAX_BYTES)
    if identity[0] != proof["sha256"]:
        raise ValueError("Legacy original digest mismatch")
    return identity


def _pair(old, base):
    _selector(old)
    _selector(base)
    if (len({old["archiveId"], old["receiptId"],
             base["archiveId"], base["receiptId"]}) != 4
            or old["stamp"] >= base["stamp"] or old["sha256"] == base["sha256"]):
        raise ValueError("Distinct chronological legacy pair required")


def _name(old, base):
    return ("bob-legacy-covered-" + old["sha256"] + "-" + base["sha256"]
            + ".json.aesgcm")


def _read_recipe(path):
    with gzip.open(path, "rb") as stream:
        payload = stream.read(recipes.MAX_RECIPE + 1)
    if len(payload) > recipes.MAX_RECIPE:
        raise ValueError("Legacy recipe exceeds decoded budget")
    return json.loads(payload)


def _verify_recipe(drive, old, base, recipe_id, root, base_path, destination):
    if not isinstance(recipe_id, str) or not _ID.fullmatch(recipe_id):
        raise ValueError("Invalid reserved replacement ID")
    if recipe_id in {old["archiveId"], old["receiptId"],
                     base["archiveId"], base["receiptId"]}:
        raise ValueError("Replacement aliases original evidence")
    name = _name(old, base)
    identity = _identity(drive, recipe_id, name,
                         recipes.MAX_RECIPE + sealing.OVERHEAD + 65536)
    cipher = root / "readback.aesgcm"
    packed = root / "readback.gz"
    _download(drive, recipe_id, identity, cipher)
    packed_sha = sealing.authenticated_recovery_digest(cipher)
    sealing.unseal(cipher, packed, packed_sha, recovery=True)
    recipe = _read_recipe(packed)
    if (recipe.get("legacyPairVersion") != 1
            or recipe.get("originalSelector") != old
            or recipe.get("baseSelector") != base
            or recipe.get("originalSha256") != old["sha256"]
            or recipe.get("baseSha256") != base["sha256"]):
        raise ValueError("Legacy recipe provenance mismatch")
    recipes.restore(recipe, base_path, destination)
    if archive.digest(destination) != old["sha256"]:
        raise ValueError("Independent legacy reconstruction mismatch")
    if _identity(drive, recipe_id, name,
                 recipes.MAX_RECIPE + sealing.OVERHEAD + 65536) != identity:
        raise ValueError("Remote recipe changed during verification")
    return identity


def prepare(drive, old, base, reserve, *, work_directory):
    """Prepare one encrypted remote recipe; never delete or change a source.

    Caller holds the existing archive coordination lock. reserve(old, base)
    must durably return a single generated Drive ID for this exact pair,
    including on retries. Keep both originals, receipts and the base protected.
    """
    _pair(old, base)
    work = Path(work_directory)
    with tempfile.TemporaryDirectory(dir=work) as temp:
        root = Path(temp)
        old_receipt = _receipt(drive, old, root, "old")
        base_receipt = _receipt(drive, base, root, "base")
        old_identity = _zip_identity(drive, old)
        base_identity = _zip_identity(drive, base)
        if not all(rotation._single_revision(drive, item["archiveId"])
                   for item in (old, base)):
            raise ValueError("Historical revisions must be retained")
        if shutil.disk_usage(root).free < (
                3 * old_identity[1] + 2 * base_identity[1] + 64 * 1024**2):
            raise ValueError("Insufficient scratch reserve")
        old_path, base_path = root / "old.zip", root / "base.zip"
        _download(drive, old["archiveId"], old_identity, old_path)
        _download(drive, base["archiveId"], base_identity, base_path)
        recipe = recipes.verified_recipe(old_path, old["sha256"], base_path,
                                         base["sha256"], root)
        if recipe is None:
            raise ValueError("No byte-exact bounded legacy recipe")
        recipe.update(legacyPairVersion=1, originalSelector=old,
                      baseSelector=base)
        raw = json.dumps(recipe, sort_keys=True, separators=(",", ":")).encode()
        if len(raw) > recipes.MAX_RECIPE:
            raise ValueError("Bounded legacy recipe exceeded")
        packed = root / "recipe.gz"
        packed.write_bytes(gzip.compress(raw, mtime=0))
        cipher = root / _name(old, base)
        sealed = sealing.seal(packed, cipher, archive.digest(packed))
        # Verify the separately supplied recovery root BEFORE any upload.
        sealing.verify_recovery(cipher, archive.digest(packed))
        if sealed["ciphertextBytes"] >= old_identity[1]:
            raise ValueError("No net archive size reduction")
        drive.preflight(sealed["ciphertextBytes"] + _RECEIPT_LIMIT)
        recipe_id = reserve(old, base)
        if (not isinstance(recipe_id, str) or not _ID.fullmatch(recipe_id)
                or recipe_id in {old["archiveId"], old["receiptId"],
                                 base["archiveId"], base["receiptId"]}):
            raise ValueError("Invalid durable recipe reservation")
        try:
            _metadata(drive, recipe_id)
        except Exception as error:
            if getattr(getattr(error, "resp", None), "status", None) != 404:
                raise
            drive.upload(cipher, sealed["ciphertextSha256"], reserved_id=recipe_id)
        identity = _verify_recipe(drive, old, base, recipe_id, root, base_path,
                                  root / "remote-restored.zip")
        if (identity[1] >= old_identity[1]
                or _zip_identity(drive, old) != old_identity
                or _zip_identity(drive, base) != base_identity
                or _identity(drive, old["receiptId"],
                             "bob-evidence-" + old["stamp"] + "-verified.json",
                             _RECEIPT_LIMIT) != old_receipt
                or _identity(drive, base["receiptId"],
                             "bob-evidence-" + base["stamp"] + "-verified.json",
                             _RECEIPT_LIMIT) != base_receipt):
            raise ValueError("Original evidence changed during preparation")
        return dict(status="legacy-replacement-prepared-originals-retained",
                    recipeDriveFileId=recipe_id, recipeBytes=identity[1],
                    recipeSha256=identity[0], original=old, protectedBase=base,
                    byteExactRemoteReadback=True, recoveryKeyVerified=True,
                    evidenceDeleted=False, deletionPermitted=False,
                    physicalBytesFreed=0)


def recover(drive, old, base, recipe_id, destination):
    """Explicit legacy reader; uses protected base and original receipt.

    This is separate from the encrypted-only normal reader. It does not require
    the old ZIP to exist, and does not confer permission to remove it.
    """
    _pair(old, base)
    destination = Path(destination)
    if destination.exists():
        raise FileExistsError(destination)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        root = Path(temp)
        _receipt(drive, old, root, "old")
        _receipt(drive, base, root, "base")
        base_identity = _zip_identity(drive, base)
        if shutil.disk_usage(root).free < (3 * base_identity[1] + 64 * 1024**2):
            raise ValueError("Insufficient recovery scratch reserve")
        base_path = root / "base.zip"
        _download(drive, base["archiveId"], base_identity, base_path)
        restored = root / "restored.zip"
        _verify_recipe(drive, old, base, recipe_id, root, base_path, restored)
        if _zip_identity(drive, base) != base_identity:
            raise ValueError("Protected base changed during recovery")
        os.link(restored, destination)
