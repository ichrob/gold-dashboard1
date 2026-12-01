"""Private historical reproducibility check on a separate host."""
import argparse
from datetime import date, datetime
import os
import sys

import gold_research_daily as daily


def database():
    import psycopg
    return psycopg.connect(os.environ["BOB_RESEARCH_DATABASE_URL"], connect_timeout=5,
                           sslmode="verify-full", application_name="bob_external_research",
                           options="-c statement_timeout=5000 -c lock_timeout=200")


def replay(day, db=database):
    with db() as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        row = conn.execute("""SELECT report FROM bob_intraday_research_daily
            WHERE run_day=%s AND version=%s""", (day, daily.center.VERSION)).fetchone()
        if not row:
            return "reference_missing"
        previous = conn.execute("""SELECT report FROM bob_intraday_research_daily
            WHERE run_day<%s AND version=%s ORDER BY run_day DESC LIMIT 1""",
            (day, daily.center.VERSION)).fetchone()
    expected = row[0]
    cutoff = datetime.fromisoformat(expected["archiveEvidence"]["archiveAsOf"])
    if cutoff.astimezone(daily.ZONE).date() != day:
        return "reference_date_mismatch"
    with db() as conn:
        rows, provenance = daily.archive.read_rows(conn, as_of=cutoff,
                                                   limit=expected["archiveEvidence"]["rowLimit"])
    actual = daily.center.run(rows)
    actual["archiveEvidence"] = provenance
    actual["forwardReview"] = daily.forward.advance(rows, actual, previous[0] if previous else None, now=cutoff)
    # These fields describe the original host and the controls observed at write time.
    reference = {k:v for k,v in expected.items() if k not in ("operatingSample","legacyReview")}
    return "matched" if daily.center.canonical(actual) == daily.center.canonical(reference) else "mismatch"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--replay", required=True, type=date.fromisoformat)
    args = parser.parse_args()
    try:
        status = replay(args.replay)
    except Exception as exc:
        print("research_failed", type(exc).__name__, file=sys.stderr)
        return 1
    print(status)
    return 0 if status == "matched" else 1


if __name__ == "__main__":
    sys.exit(main())
