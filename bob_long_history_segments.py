"""Bounded chronological research over an audited, externally stored minute stream.

Uses the existing pure spot-proxy engine. No database, network, dispatch, or
production trading dependency. Only development/validation may be scored;
holdout remains closed until the independent freeze protocol is implemented.
"""
import argparse
import json
import math
import os
from datetime import datetime, timezone

import bob_long_history_audit as history
import gold_intraday_research as lab
import bob_long_history_strategies as extras

VERSION = "bob-long-history-segments-v2"
def utc(day):
    return int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp()*1000)

STAGES = {
    "development": (utc("2021-12-07"), utc("2024-01-01")),
    "validation": (utc("2024-01-01"), utc("2025-01-01")),
}
VARIANTS = (
    ("trend", "trend", 1),
    ("fibonacci", "fibonacci", 1),
    ("breakout", "breakout", 1),
    ("trend_filtered_breakout", "breakout", 2),
    ("range", "range", 1),
    ("trend_pullback", "trend_pullback", 1),
    ("volatility_breakout", "volatility_breakout", 1),
    ("adaptive", "adaptive", 1),
    ("random_control", "random", 1),
    ("no_trade_control", "no_trade", 1),
)
BLOCKED = ("exact_bob_reference", "vwap_trend", "news_events", "full_multitimeframe")

def sessions(raw, *, limit=None):
    """Preserve natural contiguous runs; never silently reset indicators."""
    limit = lab.MAX_BARS if limit is None else limit
    if type(limit) is not int or not 1 <= limit <= lab.MAX_BARS:
        raise ValueError("invalid segment limit")
    batch, last = [], None
    for row in raw:
        t = row["openTime"]
        if type(t) is not int or t % lab.MINUTE or t < 0 or (last is not None and t <= last):
            raise ValueError("non-increasing or invalid candle time")
        if last is not None and t != last + lab.MINUTE:
            yield batch
            batch = []
        if len(batch) >= limit:
            raise ValueError("contiguous segment exceeds safe budget; no arbitrary split")
        batch.append(row)
        last = t
    if batch:
        yield batch


class Stats:
    def __init__(self):
        self.n = self.positive = self.long = self.short = 0
        self.total = self.wins = self.losses = self.drawdown = self.minutes = 0.
        self.equity = self.peak = 1.

    def add(self, trade, rows):
        v = trade["net"]
        if not math.isfinite(v) or v <= -1:
            raise ValueError("invalid normalized spot return")
        self.n += 1
        self.total += v
        self.positive += v > 0
        self.wins += max(v, 0)
        self.losses += max(-v, 0)
        self.long += trade["direction"] == 1
        self.short += trade["direction"] == -1
        self.minutes += (rows[trade["end"]]["openTime"]-trade["signalAt"])/lab.MINUTE
        self.equity *= 1+v
        if not math.isfinite(self.equity) or self.equity <= 0:
            raise ValueError("spot equity outside numeric bounds")
        self.peak = max(self.peak, self.equity)
        self.drawdown = max(self.drawdown, 1-self.equity/self.peak)

    def report(self):
        return dict(trades=self.n, netPct=100*(self.equity-1),
                    expectancyPct=100*self.total/self.n if self.n else None,
                    hitRate=self.positive/self.n if self.n else None,
                    profitFactor=self.wins/self.losses if self.losses else None,
                    closedDrawdownPct=100*self.drawdown, long=self.long, short=self.short,
                    meanSignalToExitMinutes=self.minutes/self.n if self.n else None)


def score(raw, stage):
    """Historical descriptions only; no selection from validation or holdout."""
    if any(k in os.environ for k in ("RENDER", "RENDER_SERVICE_ID", "RENDER_EXTERNAL_URL")):
        raise ValueError("external executor required; no Render fallback")
    if stage not in STAGES:
        raise ValueError("holdout locked; choose development or validation")
    start, stop = STAGES[stage]
    totals, years = {}, {}
    counts = dict(segments=0, bars=0, warmupOrShortSegments=0)
    for batch in sessions(raw):
        # Exclude all subsequent candles from indicator input. Keep the
        # preceding natural session prefix for exact recursive EMA warmup.
        if batch[0]["openTime"] >= stop:
            break
        if batch[-1]["openTime"] < start:
            continue
        rows = lab.normalize([r for r in batch if r["openTime"] < stop])
        left = next(i for i,r in enumerate(rows) if r["openTime"] >= start)
        counts["segments"] += 1
        counts["bars"] += len(rows)-left
        if max(left,lab.WARMUP)+60 >= len(rows):
            counts["warmupOrShortSegments"] += 1
            continue
        f = lab.features(rows)
        for label, name, confirm in VARIANTS:
            for cost in (8,24):
                key = f"{label}:{cost}"
                total = totals.setdefault(key,Stats())
                if name in extras.EXTRA:
                    result = extras.evaluate(rows,f,left,len(rows),name,hold=60,cost=cost)
                else:
                    result = lab.evaluate(rows,f,left,len(rows),name,hold=60,
                                          mode="fixed_time",cost=cost,confirm=confirm,
                                          return_trades=True)
                for trade in result["tradeEvidence"]:
                    if not start <= trade["signalAt"] <= rows[trade["end"]]["openTime"] < stop:
                        raise ValueError("trade crossed frozen cohort boundary")
                    total.add(trade,rows)
                    year = str(datetime.fromtimestamp(trade["signalAt"]/1000,timezone.utc).year)
                    years.setdefault(key,{}).setdefault(year,Stats()).add(trade,rows)
    return dict(version=VERSION, engine=lab.VERSION, stage=stage,
                status="descriptive_only" if counts["bars"] else "no_stage_data",
                counts=counts, stageStart=start, stageEndExclusive=stop,
                results={f"{label}:{cost}":totals.get(f"{label}:{cost}",Stats()).report()
                         for label,_,_ in VARIANTS for cost in (8,24)},
                years={k:{y:s.report() for y,s in v.items()} for k,v in years.items()},
                blocked=list(BLOCKED), holdMinutes=60, costBpsPerSide=[8,24],
                metricKind="normalized spot proxy, not risk-sized or executable KO portfolio",
                holdoutOpened=False, strategySelected=False,
                fullHistoryAccepted=False, productNetValidated=False,
                liveRuleChanged=False, automaticOrder=False)


def run(candles, calendar, *, candle_sha, calendar_sha, source, start, end, stage):
    if stage not in STAGES:
        raise ValueError("holdout locked")
    proof = history.audit(candles,calendar,candle_sha=candle_sha,calendar_sha=calendar_sha,
                          source=source,start=start,end=end)
    with open(candles,"rb") as stream:
        if history.digest(stream) != candle_sha:
            raise ValueError("source changed after audit")
        report = score((json.loads(line) for line in history.lines(stream)),stage)
        if history.digest(stream) != candle_sha:
            raise ValueError("source changed during scoring")
    report["inputAudit"] = proof
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("candles")
    p.add_argument("calendar")
    p.add_argument("--candle-sha",required=True)
    p.add_argument("--calendar-sha",required=True)
    p.add_argument("--source",required=True)
    p.add_argument("--start",required=True,type=int)
    p.add_argument("--end",required=True,type=int)
    p.add_argument("--stage",required=True,choices=tuple(STAGES))
    print(json.dumps(run(**vars(p.parse_args())),sort_keys=True,allow_nan=False))


if __name__ == "__main__":
    main()
