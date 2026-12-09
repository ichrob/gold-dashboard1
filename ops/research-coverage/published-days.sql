-- The verified weekly publisher uses better-v1-20261019 and Swiss 08:00–22:00 sessions.
-- Only settled, source-published day counts feed the long-lived daily archive.
CREATE VIEW IF NOT EXISTS bob_research_closed_weekly_days_v1 AS
SELECT 'better-v1-20261019' AS campaign, json_extract(j.value,'$.day') AS day,
       w.at AS reported_at, json_extract(j.value,'$.observed') AS observed,
       json_extract(j.value,'$.valid') AS valid, json_extract(j.value,'$.expected') AS expected
FROM bob_weekly_result_v1 AS w,
     json_each(CASE WHEN json_valid(w.payload) THEN w.payload END,'$.rows') AS j
WHERE w.id=1 AND j.type='object' AND w.at>0
  AND json_extract(w.payload,'$.at')=w.at
  AND json_type(j.value,'$.closed')='true'
  AND json_type(j.value,'$.day')='text'
  AND json_extract(j.value,'$.day')=date(json_extract(j.value,'$.day'),'+0 days')
  AND json_type(j.value,'$.expected')='integer'
  AND json_type(j.value,'$.observed')='integer'
  AND json_type(j.value,'$.valid')='integer'
  AND json_extract(j.value,'$.expected')>0
  AND json_extract(j.value,'$.observed') BETWEEN 0 AND json_extract(j.value,'$.expected')
  AND json_extract(j.value,'$.valid') BETWEEN 0 AND json_extract(j.value,'$.observed');

CREATE TRIGGER IF NOT EXISTS bob_research_weekly_insert_v1
AFTER INSERT ON bob_weekly_result_v1 WHEN NEW.id=1
BEGIN
  INSERT INTO bob_research_coverage_daily_v1(campaign,day,reported_at,observed,valid,expected)
  SELECT campaign,day,reported_at,observed,valid,expected FROM bob_research_closed_weekly_days_v1 WHERE true
  ON CONFLICT(campaign,day) DO UPDATE SET reported_at=excluded.reported_at,
    observed=excluded.observed,valid=excluded.valid,expected=excluded.expected
  WHERE excluded.reported_at>=bob_research_coverage_daily_v1.reported_at
    AND (excluded.observed,excluded.valid,excluded.expected) <>
        (bob_research_coverage_daily_v1.observed,bob_research_coverage_daily_v1.valid,bob_research_coverage_daily_v1.expected);
END;

CREATE TRIGGER IF NOT EXISTS bob_research_weekly_update_v1
AFTER UPDATE OF at,payload ON bob_weekly_result_v1 WHEN NEW.id=1
BEGIN
  INSERT INTO bob_research_coverage_daily_v1(campaign,day,reported_at,observed,valid,expected)
  SELECT campaign,day,reported_at,observed,valid,expected FROM bob_research_closed_weekly_days_v1 WHERE true
  ON CONFLICT(campaign,day) DO UPDATE SET reported_at=excluded.reported_at,
    observed=excluded.observed,valid=excluded.valid,expected=excluded.expected
  WHERE excluded.reported_at>=bob_research_coverage_daily_v1.reported_at
    AND (excluded.observed,excluded.valid,excluded.expected) <>
        (bob_research_coverage_daily_v1.observed,bob_research_coverage_daily_v1.valid,bob_research_coverage_daily_v1.expected);
END;

-- Also capture a report published before the triggers were installed.
INSERT INTO bob_research_coverage_daily_v1(campaign,day,reported_at,observed,valid,expected)
SELECT campaign,day,reported_at,observed,valid,expected FROM bob_research_closed_weekly_days_v1 WHERE true
ON CONFLICT(campaign,day) DO UPDATE SET reported_at=excluded.reported_at,
  observed=excluded.observed,valid=excluded.valid,expected=excluded.expected
WHERE excluded.reported_at>=bob_research_coverage_daily_v1.reported_at
  AND (excluded.observed,excluded.valid,excluded.expected) <>
      (bob_research_coverage_daily_v1.observed,bob_research_coverage_daily_v1.valid,bob_research_coverage_daily_v1.expected);

-- Dec 1 had already rotated out of the published report when this archive was repaired.
-- Reconstruct this past Swiss trading session from the retained source slots only.
-- The timestamp records when the aggregate was rebuilt. Missing slots stay missing.
INSERT INTO bob_research_coverage_daily_v1(campaign,day,reported_at,observed,valid,expected)
SELECT 'better-v1-20261019','2026-12-01',unixepoch()*1000,COUNT(*),SUM(valid),
       (unixepoch('2026-12-01 21:00:00')-unixepoch('2026-12-01 07:00:00'))/30
FROM bob_weekly_inputs_v1
WHERE kind='o' AND day='2026-12-01'
  AND slot>=unixepoch('2026-12-01 07:00:00')*1000
  AND slot<unixepoch('2026-12-01 21:00:00')*1000
HAVING MIN(slot)=unixepoch('2026-12-01 07:00:00')*1000
   AND MAX(slot)=unixepoch('2026-12-01 20:59:30')*1000
   AND COUNT(*)=COUNT(valid)
   AND SUM(slot%30000<>0 OR valid NOT IN (0,1))=0
ON CONFLICT(campaign,day) DO NOTHING;
