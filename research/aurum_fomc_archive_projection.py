"""Offline verification of the eight official linked 2024 FOMC PDF originals.

Only an unsigned receipt for the existing independent research owner.
Never fetches a URL, changes a model, opens holdout data, or grants acceptance.
The observed receipt clock is today's archive download, not a 2024 first-seen
or historical vintage clock. PDF bytes are distinct from rendered HTML text.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import re
import stat
import subprocess
import unicodedata

ARCHIVE = "https://www.federalreserve.gov/newsevents/pressreleases/2024-press-fomc.htm"
RIGHTS = "https://www.federalreserve.gov/disclaimer.htm"
PAGE_BASE = "https://www.federalreserve.gov/newsevents/pressreleases/monetary"
PDF_BASE = "https://www.federalreserve.gov/monetarypolicy/files/monetary"
CALENDAR = (
    ("2024-01-31", "2024-01-31T19:00:00.000Z", "EST"),
    ("2024-03-20", "2024-03-20T18:00:00.000Z", "EDT"),
    ("2024-05-01", "2024-05-01T18:00:00.000Z", "EDT"),
    ("2024-06-12", "2024-06-12T18:00:00.000Z", "EDT"),
    ("2024-07-31", "2024-07-31T18:00:00.000Z", "EDT"),
    ("2024-09-18", "2024-09-18T18:00:00.000Z", "EDT"),
    ("2024-11-07", "2024-11-07T19:00:00.000Z", "EST"),
    ("2024-12-18", "2024-12-18T19:00:00.000Z", "EST"),
)
MAX_PDF_BYTES = 2_000_000
MAX_TEXT_BYTES = 65_536
MAX_TOTAL_PDF_BYTES = 16_000_000
FIELDS = frozenset(("day", "releaseAt", "pageUrl", "pdfUrl", "observedAt",
                    "pdfBytes", "pdfSha", "visibleTextBytes", "visibleTextSha", "releaseZone"))
SHA = re.compile(r"^[0-9a-f]{64}$")
STAMP = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December")
TYPO = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"',
                      "\u2010": "-", "\u2011": "-", "\u2013": "-", "\u2212": "-"})


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def clock(value: str) -> datetime:
    if not isinstance(value, str) or not STAMP.fullmatch(value):
        raise ValueError("noncanonical observation time")
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)


def bounded_file(path: Path, limit: int) -> bytes:
    meta = path.lstat()
    if not stat.S_ISREG(meta.st_mode) or not 0 < meta.st_size <= limit:
        raise ValueError("unexpected archive file")
    # Do not follow an unexpected symlink or read a second unbounded file.
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(fd, "rb") as stream:
        data = stream.read(limit + 1)
    if len(data) != meta.st_size or len(data) > limit:
        raise ValueError("archive size changed")
    return data


def source_row(row: dict, expected: tuple[str, str, str], now: datetime) -> None:
    if not isinstance(row, dict) or set(row) != FIELDS:
        raise ValueError("unexpected observation fields")
    day, release_at, zone = expected
    ymd = day.replace("-", "")
    if (row["day"], row["releaseAt"], row["releaseZone"]) != expected:
        raise ValueError("not the frozen 2024 calendar")
    if row["pageUrl"] != PAGE_BASE + ymd + "a.htm" or row["pdfUrl"] != PDF_BASE + ymd + "a1.pdf":
        raise ValueError("wrong linked official resource")
    if not clock(release_at) <= clock(row["observedAt"]) <= now:
        raise ValueError("invalid archive observation clock")
    for n, key, maximum in ((row["pdfBytes"], "pdfSha", MAX_PDF_BYTES),
                             (row["visibleTextBytes"], "visibleTextSha", MAX_TEXT_BYTES)):
        if type(n) is not int or not 0 < n <= maximum or not isinstance(row[key], str) or not SHA.fullmatch(row[key]):
            raise ValueError("invalid length or digest")


def normalize(text: str) -> str:
    # Preserve wording and all numbers; only typography and layout whitespace.
    return " ".join(unicodedata.normalize("NFKC", text).translate(TYPO).split())


def day_label(label: str) -> str:
    m = re.fullmatch(r"([A-Za-z]+) (\d{1,2}), (\d{4})", label.strip())
    if not m or m[1] not in MONTHS:
        raise ValueError("unexpected official date label")
    return f"{m[3]}-{MONTHS.index(m[1])+1:02d}-{int(m[2]):02d}"


def verify_statement_text(page_text: str, page_one: str, page_two: str,
                          expected: tuple[str, str, str]) -> bytes:
    day, _, zone = expected
    release_label = "For release at 2:00 p.m. " + zone
    heading = "Federal Reserve issues FOMC statement"
    visible_lines = [line.strip() for line in page_text.splitlines() if line.strip()]
    pdf_lines = [line.strip() for line in page_one.splitlines() if line.strip()]
    if len(visible_lines) < 5 or day_label(visible_lines[0]) != day or visible_lines[1:3] != [heading, release_label]:
        raise ValueError("visible page release identity")
    if len(pdf_lines) < 3 or pdf_lines[0] != release_label or day_label(pdf_lines[1]) != day:
        raise ValueError("PDF release identity")
    # These layout delimiters were observed on these eight linked originals.
    # The original statement occupies pages 1 and 2. The attachment and press
    # contact are not part of the statement. Do not remove arbitrary text.
    lead, media = "Recent indicators", "For media inquiries"
    if page_text.count(lead) != 1 or page_text.count(media) != 1 or page_one.count(lead) != 1:
        raise ValueError("ambiguous statement boundary")
    p1_body, p1_end = page_one.split("\n(more)", 1) if page_one.count("\n(more)") == 1 else ("", "invalid")
    if not p1_body or p1_end.strip() not in ("", "-2-"):
        raise ValueError("PDF first-page boundary")
    p2 = page_two.lstrip("\n\r\f")
    # Poppler can concatenate the page number '-2' with the next alphabetic
    # word; remove it only at the exact start of the second extracted page.
    p2 = re.sub(r"^-2-?\s*(?=[A-Za-z])", "", p2, count=1)
    footer = "\n-0Attachment\nFor media inquiries"
    if p2.count(footer) != 1:
        raise ValueError("PDF second-page boundary")
    a = normalize(page_text[page_text.index(lead):page_text.index(media)])
    b = normalize(p1_body[p1_body.index(lead):] + " " + p2.split(footer, 1)[0])
    if len(a.encode()) < 100 or a != b:
        raise ValueError("statement contents disagree")
    return a.encode("utf-8")


def extract_pdf_page(path: Path, page: int) -> str:
    # Local tool only. No shell, no URL, no unbounded whole-document extraction.
    p = subprocess.run(["pdftotext", "-f", str(page), "-l", str(page), str(path), "-"],
                       capture_output=True, timeout=8, check=True)
    if len(p.stdout) > MAX_TEXT_BYTES:
        raise ValueError("oversized extracted page")
    return p.stdout.decode("utf-8", errors="strict")


def project_archive(directory: Path, now: datetime, extract_page=extract_pdf_page) -> dict:
    if os.environ.get("RENDER") or os.environ.get("RENDER_SERVICE_ID"):
        raise ValueError("external-only research")
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("a timezone-aware verification clock is required")
    rows = json.loads(bounded_file(directory / "observations.json", MAX_TEXT_BYTES))
    if not isinstance(rows, list) or len(rows) != len(CALENDAR):
        raise ValueError("exactly eight 2024 statements required")
    entries, total_pdf = [], 0
    for row, expected in zip(rows, CALENDAR):
        source_row(row, expected, now)
        path = directory / (expected[0] + ".pdf")
        pdf = bounded_file(path, MAX_PDF_BYTES)
        visible = bounded_file(directory / (expected[0] + ".visible.txt"), MAX_TEXT_BYTES)
        total_pdf += len(pdf)
        if total_pdf > MAX_TOTAL_PDF_BYTES:
            raise ValueError("archive resource bound")
        if (not pdf.startswith(b"%PDF-") or len(pdf) != row["pdfBytes"] or digest(pdf) != row["pdfSha"]
                or len(visible) != row["visibleTextBytes"] or digest(visible) != row["visibleTextSha"]):
            raise ValueError("original file readback mismatch")
        body = verify_statement_text(visible.decode("utf-8", "strict"),
                                     extract_page(path, 1), extract_page(path, 2), expected)
        # Check the actual same bytes again after extraction.
        if bounded_file(path, MAX_PDF_BYTES) != pdf:
            raise ValueError("PDF changed during projection")
        entries.append({**row, "statementBodyBytes": len(body), "statementBodySha": digest(body),
                        "pdfHtmlStatementMatch": True})
    payload = {
        "schema": "aurum-fomc-2024-unsigned-linked-pdf-archive-v1",
        "status": "DATED_RELEASE_CONTEXT_ONLY",
        "action": "WAIT",
        "archiveUrl": ARCHIVE,
        "rightsUrl": RIGHTS,
        "entries": entries,
        "matchedStatements": len(entries),
        "totalPdfBytes": total_pdf,
        "sourceKind": "official-linked-pdf-and-rendered-page-text",
        "rawHtmlAcquired": False,
        "independentAccepted": False,
        "independentCalendarAccepted": False,
        "sourceRightsAccepted": False,
        "historicalReceiptVerified": False,
        "intradayFactor": False,
        "calibrationEligible": False,
        "holdoutOpened": False,
        "productionEligible": False,
        "realOrders": False,
        "renderCalls": 0,
        "d1Reads": 0,
        "d1Writes": 0,
        "aivenUsed": False,
    }
    return {"payload": payload, "payloadSha": digest(canonical(payload)), "signature": None}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    print(json.dumps(project_archive(args.directory, datetime.now(timezone.utc)),
                     indent=2, sort_keys=True, ensure_ascii=False))


if __name__ == "__main__":
    main()
