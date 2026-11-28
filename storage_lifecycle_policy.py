"""Owner-approved storage lifecycle; no autonomous authority to delete evidence."""
import gzip
import io

RULE_VERSION = "bob-storage-lifecycle-v1"
REDUNDANT_REPORT_GRACE_HOURS = 24
MAX_RAW_BATCH_BYTES = 2 * 1024 * 1024

def compress_batch(raw):
    """Return deterministic, lossless gzip only when it actually saves bytes.

    This is a local, bounded check, not a remote-storage or deletion receipt.
    A caller must still complete its existing archive and read-back verification.
    """
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_RAW_BATCH_BYTES:
        raise ValueError("Archive input exceeds bounded batch")
    blob = gzip.compress(raw, compresslevel=6, mtime=0)
    if len(blob) >= len(raw):
        return None
    with gzip.GzipFile(fileobj=io.BytesIO(blob), mode="rb") as stream:
        restored = stream.read(len(raw) + 1)
    if restored != raw:
        raise ValueError("Local compression round-trip mismatch")
    return blob

def report():
    """Expose the rule, never claim that cleanup or physical reclamation ran."""
    return {
        "version": RULE_VERSION,
        "redundantCopies": "deduplicate-or-delete-after-proven-equivalence",
        "supersededReportGraceHours": REDUNDANT_REPORT_GRACE_HOURS,
        "uniqueCompletedEvidence": "summarize-and-losslessly-compress",
        "removeOriginalPayload": "only-after-verified-retrieval-and-existing-guards",
        "maxRawBatchBytes": MAX_RAW_BATCH_BYTES,
        "additionalBackupOfProvenDuplicates": False,
        "physicalBytesFreed": None,
    }
