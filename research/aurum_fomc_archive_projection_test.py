"""Synthetic offline regressions; no real source or newly opened holdout."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from datetime import datetime, timezone

from aurum_fomc_archive_projection import (
    CALENDAR, PAGE_BASE, PDF_BASE, MONTHS, canonical, digest, normalize,
    project_archive, verify_statement_text, source_row,
)

NOW = datetime(2026, 12, 9, 23, 0, tzinfo=timezone.utc)
OBSERVED = "2026-12-09T22:52:00.000Z"
FICTITIOUS = ("Recent indicators describe an entirely synthetic test document "
              "containing 12 reference units, a fixed title and a stable "
              "sequence of words used only to verify archive parsing. ")
PART_TWO = "The synthetic fixture's second page contains 34 reference units."
TITLE = "Federal Reserve issues FOMC statement"


def fixture(expected):
    day, release_at, zone = expected
    y, m, d = day.split("-")
    visible_date = f"{MONTHS[int(m)-1]} {d}, {y}"
    pdf_date = f"{MONTHS[int(m)-1]} {int(d)}, {y}"
    release = "For release at 2:00 p.m. " + zone
    visible = (visible_date + "\n\n" + TITLE + "\n\n" + release + "\n\nShare\n\n" +
               FICTITIOUS + "\n\n" + PART_TWO + "\n\nFor media inquiries, test only.").encode()
    pdf = b"%PDF-1.7 synthetic placeholder -- never a real PDF observation"
    p1 = release + "\n\n" + pdf_date + "\n\n" + FICTITIOUS + "\n(more)\n\n\f"
    p2 = "-2" + PART_TWO.replace("fixture's", "fixture’s") + "\n-0Attachment\nFor media inquiries, test only.\n\f"
    ymd = day.replace("-", "")
    row = {"day": day, "releaseAt": release_at, "releaseZone": zone,
           "pageUrl": PAGE_BASE + ymd + "a.htm", "pdfUrl": PDF_BASE + ymd + "a1.pdf",
           "observedAt": OBSERVED, "pdfBytes": len(pdf), "pdfSha": digest(pdf),
           "visibleTextBytes": len(visible), "visibleTextSha": digest(visible)}
    return row, pdf, visible, p1, p2


class ArchiveProjectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.rows = []
        self.pages = {}
        for expected in CALENDAR:
            row, pdf, visible, p1, p2 = fixture(expected)
            self.rows.append(row)
            day = expected[0]
            (self.directory / (day + ".pdf")).write_bytes(pdf)
            (self.directory / (day + ".visible.txt")).write_bytes(visible)
            self.pages[day] = (p1, p2)
        self.write_rows()

    def write_rows(self):
        (self.directory / "observations.json").write_text(json.dumps(self.rows), encoding="utf-8")

    def extract(self, path, page):
        return self.pages[path.stem][page - 1]

    def project(self):
        return project_archive(self.directory, NOW, self.extract)

    def test_complete_projection_cannot_approve(self):
        receipt = self.project()
        p = receipt["payload"]
        self.assertEqual(receipt["payloadSha"], digest(canonical(p)))
        self.assertEqual(p["matchedStatements"], 8)
        self.assertEqual(p["action"], "WAIT")
        self.assertIsNone(receipt["signature"])
        for key in ("rawHtmlAcquired", "independentAccepted", "sourceRightsAccepted",
                    "historicalReceiptVerified", "intradayFactor", "calibrationEligible",
                    "holdoutOpened", "productionEligible", "realOrders"):
            self.assertIs(p[key], False)
        self.assertTrue(all(e["pdfHtmlStatementMatch"] for e in p["entries"]))

    def test_exact_wording_and_number_changes_fail(self):
        _, _, text, p1, p2 = fixture(CALENDAR[0])
        body = verify_statement_text(text.decode(), p1, p2, CALENDAR[0])
        self.assertEqual(body, normalize(FICTITIOUS + " " + PART_TWO).encode())
        for altered in (p2.replace("34", "35"), p2.replace("reference", "other")):
            with self.subTest(altered=altered):
                with self.assertRaisesRegex(ValueError, "contents disagree"):
                    verify_statement_text(text.decode(), p1, altered, CALENDAR[0])

    def test_missing_layout_boundary_fails(self):
        _, _, text, p1, p2 = fixture(CALENDAR[0])
        with self.assertRaises(ValueError):
            verify_statement_text(text.decode(), p1.replace("(more)", ""), p2, CALENDAR[0])

    def test_release_identity_in_both_formats(self):
        _, _, text, p1, p2 = fixture(CALENDAR[0])
        with self.assertRaises(ValueError):
            verify_statement_text(text.decode().replace("EST", "EDT", 1), p1, p2, CALENDAR[0])
        with self.assertRaises(ValueError):
            verify_statement_text(text.decode(), p1.replace("January 31", "January 30"), p2, CALENDAR[0])

    def test_wrong_pdf_bytes_fail_before_extractor(self):
        (self.directory / (CALENDAR[0][0] + ".pdf")).write_bytes(b"%PDF-1.7 altered")
        def forbidden(*args):
            self.fail("wrong bytes reached extractor")
        with self.assertRaisesRegex(ValueError, "readback mismatch"):
            project_archive(self.directory, NOW, forbidden)

    def test_wrong_source_and_holdout_identity(self):
        for change in ({"pdfUrl": "https://example.invalid/file.pdf"},
                       {"day": "2025-01-29"}, {"releaseAt": "2024-01-31T18:00:00.000Z"},
                       {"observedAt": "2027-01-01T00:00:00.000Z"},
                       {"observedAt": "2024-01-31T18:00:00.000Z"},
                       {"untrusted": True}):
            with self.subTest(change=change):
                with self.assertRaises(ValueError):
                    source_row({**self.rows[0], **change}, CALENDAR[0], NOW)

    def test_duplicate_or_missing_row_fails(self):
        self.rows[1] = self.rows[0].copy()
        self.write_rows()
        with self.assertRaises(ValueError):
            self.project()
        self.rows.pop()
        self.write_rows()
        with self.assertRaises(ValueError):
            self.project()

    def test_symlink_is_not_original_file(self):
        first = self.directory / (CALENDAR[0][0] + ".pdf")
        target = self.directory / "target.pdf"
        first.rename(target)
        first.symlink_to(target)
        with self.assertRaises(ValueError):
            self.project()

    def test_render_is_rejected_before_reading(self):
        with patch.dict(os.environ, {"RENDER": "true"}):
            with self.assertRaisesRegex(ValueError, "external-only"):
                self.project()


if __name__ == "__main__":
    unittest.main()
