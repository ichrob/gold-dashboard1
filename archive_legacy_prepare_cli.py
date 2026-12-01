"""One explicit legacy-pair preparation, using the existing archive lock.

Run only on the authorized archive maintenance host. No automatic invocation,
database export, original mutation or deletion; the original receipts remain
unchanged. The selection contains public-to-the-owner object IDs/digests only,
not credentials. Existing environment supplies all authentication.
"""
import argparse
from contextlib import nullcontext
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import stat

import archive_legacy_rotation as legacy


def execute(db, drive_factory, old, base, work):
    legacy._pair(old, base)
    pair = {"original": old, "protectedBase": base}
    binding = json.dumps(pair, sort_keys=True, separators=(",", ":"))
    attempt = "legacy-pair-" + hashlib.sha256(binding.encode()).hexdigest()[:40]
    day = datetime.strptime(old["stamp"], "%Y%m%dT%H%M%SZ").date()
    with db() as coordination:
        acquired = coordination.execute(
            "SELECT pg_try_advisory_lock(hashtext('bob_storage_maintenance_v1'))"
        ).fetchone()
        coordination.commit()
        if acquired != (True,):
            return dict(status="busy", evidenceDeleted=False,
                        deletionPermitted=False, physicalBytesFreed=0)
        # The factory uses this same connection for existing encrypted-store
        # credentials, not another pool or an evidence-data query.
        with coordination.transaction():
            drive = drive_factory(coordination)

        def reserve(original, protected):
            if original != old or protected != base:
                raise ValueError("Reservation pair changed")
            with coordination.transaction():
                row = coordination.execute(
                    "SELECT status,receipt FROM bob_archive_attempts "
                    "WHERE day=%s AND attempt=%s FOR UPDATE",
                    (day, attempt)).fetchone()
                if row:
                    state = row[1]
                    if (row[0] not in ("legacy-recipe-reserved", "legacy-replacement-prepared")
                            or state.get("original") != old
                            or state.get("protectedBase") != base
                            or not legacy._ID.fullmatch(str(state.get("recipeDriveFileId", "")))):
                        raise ValueError("Existing reservation does not match pair")
                    return state["recipeDriveFileId"]
                reserved = drive.api.files().generateIds(
                    count=1, space="drive", type="files").execute()["ids"][0]
                if not isinstance(reserved, str) or not legacy._ID.fullmatch(reserved):
                    raise ValueError("Invalid reservation")
                if reserved in {old["archiveId"], old["receiptId"],
                                base["archiveId"], base["receiptId"]}:
                    raise ValueError("Reservation aliases evidence")
                state = dict(pair, recipeDriveFileId=reserved,
                             deletionPermitted=False, evidenceDeleted=False)
                coordination.execute(
                    "INSERT INTO bob_archive_attempts(day,attempt,status,receipt) "
                    "VALUES(%s,%s,'legacy-recipe-reserved',%s::jsonb)",
                    (day, attempt, json.dumps(state)))
                return reserved

        result = legacy.prepare(drive, old, base, reserve, work_directory=work)
        with coordination.transaction():
            saved = coordination.execute(
                "UPDATE bob_archive_attempts SET status='legacy-replacement-prepared',"
                "updated_at=now(),receipt=%s::jsonb WHERE day=%s AND attempt=%s "
                "AND status IN ('legacy-recipe-reserved','legacy-replacement-prepared') "
                "AND receipt->>'recipeDriveFileId'=%s",
                (json.dumps(result), day, attempt, result["recipeDriveFileId"]))
            if saved.rowcount != 1:
                raise ValueError("Durable legacy reservation lost")
        return result


def main():
    from archive_worker import metadata_db
    from archive_runtime import drive_client
    from drive_evidence_archive import GoogleDrive

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selection", type=Path, required=True)
    parser.add_argument("--prepare-only", action="store_true", required=True)
    args = parser.parse_args()
    if args.selection.stat().st_size > 16384:
        parser.error("Selection exceeds bounded size")
    selection = json.loads(args.selection.read_bytes())
    if not isinstance(selection, dict) or set(selection) != {"original", "protectedBase"}:
        parser.error("Explicit pair selection required")
    # No implicit /tmp directory on a production host: use the configured,
    # private authorized archive staging directory.
    work = Path(os.environ["BOB_ARCHIVE_WORK_DIRECTORY"])
    if (not work.is_dir() or work.is_symlink()
            or stat.S_IMODE(work.stat().st_mode) & 0o077):
        parser.error("Private archive staging directory required")
    def factory(coordination):
        if os.environ.get("BOB_ARCHIVE_CREDENTIAL_SOURCE") == "encrypted-store":
            return drive_client(lambda: nullcontext(coordination))
        return GoogleDrive()
    try:
        result = execute(metadata_db, factory, selection["original"],
                         selection["protectedBase"], work)
    except Exception as error:
        # No exception text, credentials, content or DSN in CLI output.
        print(json.dumps(dict(status="blocked", errorType=type(error).__name__,
                              evidenceDeleted=False, deletionPermitted=False,
                              physicalBytesFreed=0)))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "legacy-replacement-prepared-originals-retained" else 1


if __name__ == "__main__":
    raise SystemExit(main())
