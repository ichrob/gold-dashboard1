"""Bounded synthetic PostgreSQL-18 memory mechanism proof, CI ONLY.

No application DB access, production trigger, memory pressure injection,
cache eviction or settings change. Host counters describe the isolated
database container, not Render. Observations never prove production cause.
"""
import json
import os
import re
import subprocess
import threading
import time
import unittest
import uuid

def cgroup_snapshot(text, current):
    """Return available nonnegative byte/event counters; missing != zero."""
    allowed = ("anon", "file", "shmem", "file_mapped", "file_dirty",
               "inactive_file", "active_file", "kernel", "pgscan", "pgsteal",
               "workingset_refault_file")
    values = {}
    for line in text.splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[0] in allowed:
            if fields[0] in values:
                raise ValueError("duplicate cgroup field")
            value = int(fields[1])
            if value < 0:
                raise ValueError("negative cgroup field")
            values[fields[0]] = value
    if current is not None:
        value = int(current.strip())
        if value < 0:
            raise ValueError("negative memory.current")
        values["current"] = value
    return values


def process_bytes(raw):
    """One backend's smaps_rollup; overlapping categories are never summed."""
    fields = {"Rss", "Pss", "Anonymous", "Pss_Anon", "Pss_File", "Pss_Shmem",
              "Shared_Clean", "Shared_Dirty", "Private_Clean", "Private_Dirty"}
    values = {}
    for line in raw.splitlines():
        key, _, value = line.partition(":")
        if key in fields:
            match = re.fullmatch(r"\s*(\d+)\s+kB\s*", value)
            if not match or key in values:
                raise ValueError("invalid smaps counter")
            values[key] = int(match[1]) * 1024
    return values


def pressure_totals(raw):
    """Cgroup PSI stall time in microseconds for some/all runnable tasks."""
    totals = {}
    for line in raw.splitlines():
        fields = line.split()
        if fields and fields[0] in ("some", "full"):
            values = [x[6:] for x in fields[1:] if x.startswith("total=")]
            if len(values) != 1 or not values[0].isdigit() or fields[0] in totals:
                raise ValueError("invalid pressure total")
            totals[fields[0]] = int(values[0])
    return totals


def memory_events(raw):
    counts = {}
    for line in raw.splitlines():
        fields = line.split()
        if fields and fields[0] in {"low", "high", "max", "oom", "oom_kill",
                                    "oom_group_kill"}:
            if len(fields) != 2 or not fields[1].isdigit() or fields[0] in counts:
                raise ValueError("invalid memory event counter")
            counts[fields[0]] = int(fields[1])
    return counts


def stable_delta(before, after):
    """Group-complete, same-reset-epoch monotonic counter deltas only."""
    if not before or before.keys() != after.keys():
        return None
    total = None
    observed = None
    for key, (epoch, values) in before.items():
        new_epoch, new = after[key]
        if epoch is None or epoch != new_epoch or len(values) != len(new):
            return None
        if total is None:
            total = [0] * len(values)
            observed = [False] * len(values)
        for i, (a, b) in enumerate(zip(values, new)):
            if a is None and b is None:
                continue  # not applicable; do not fabricate a zero measurement
            if a is None or b is None or b < a:
                return None
            total[i] += int(b-a)
            observed[i] = True
    return [value if seen else None for value, seen in zip(total, observed)]


class RamCauseCounterTests(unittest.TestCase):
    def test_process_and_pressure_units_and_coverage(self):
        self.assertEqual(process_bytes("Rss: 7 kB\nPss_Shmem: 1 kB"),
                         {"Rss": 7168, "Pss_Shmem": 1024})
        self.assertEqual(pressure_totals("some avg10=0.00 total=12"), {"some": 12})
        self.assertEqual(memory_events("high 0\noom_kill 2"), {"high": 0, "oom_kill": 2})
        self.assertEqual(cgroup_snapshot("file 100\nshmem 50", None),
                         {"file": 100, "shmem": 50})
        for raw in ("Pss: 1 B", "Rss: 1 kB\nRss: 2 kB"):
            with self.assertRaises(ValueError):
                process_bytes(raw)
        with self.assertRaises(ValueError):
            pressure_totals("full total=-1")

    def test_current_only_snapshot_validates_read_and_time_bracket(self):
        for raw, times, expected in (
                ("12345\n", (10, 20), {"current": 12345, "sampledFromUnixNs": 10,
                                     "sampledToUnixNs": 20}),
                ("0", (10, 10), {"current": 0, "sampledFromUnixNs": 10,
                                  "sampledToUnixNs": 10}),
                ("-1", (10, 20), {}),
                ("1 2", (10, 20), {}),
                ("123", (20, 10), {})):
            with self.subTest(raw=raw, times=times):
                ticks = iter(times)
                self.assertEqual(current_only_snapshot(lambda: raw, lambda: next(ticks)),
                                 expected)

    def test_bracketed_current_requires_complete_in_statement_samples(self):
        def snap(a, b, v):
            return dict(sampledFromUnixNs=a, sampledToUnixNs=b, current=v)
        self.assertEqual(bracketed_current([snap(10,20,5), snap(11,19,7),
            snap(9,15,999), snap(19,21,999), snap(18,12,999),
            snap(11,19,-1), {}, snap(11,19,0)],10,20), [5,7,0])
        self.assertEqual(bracketed_current([snap(10,20,5)],20,10), [])

    def test_missing_cgroup_fields_remain_missing(self):
        self.assertEqual(cgroup_snapshot("anon 100\nfile 80\n", "200"),
                         {"anon": 100, "file": 80, "current": 200})
        self.assertEqual(cgroup_snapshot("kernel 10\n", None), {"kernel": 10})

    def test_invalid_or_duplicate_counter(self):
        for raw in ("anon -1", "anon 1\nanon 2"):
            with self.assertRaises(ValueError):
                cgroup_snapshot(raw, None)

    def test_reset_and_incomplete_groups_rejected(self):
        self.assertIsNone(stable_delta({"a": (1, [2])}, {"a": (2, [4])}))
        self.assertIsNone(stable_delta({"a": (1, [2])}, {"b": (1, [4])}))
        self.assertIsNone(stable_delta({"a": (1, [2])}, {"a": (1, [1])}))
        self.assertIsNone(stable_delta({"a": (None, [2])}, {"a": (None, [4])}))
        self.assertIsNone(stable_delta({"a": (1, [2])}, {"a": (1, [None])}))
        self.assertEqual(stable_delta({"a": (1, [2]), "b": (2, [4])},
                                      {"a": (1, [3]), "b": (2, [8])}), [5])
        self.assertEqual(stable_delta({"a": (1, [None, 2])},
                                      {"a": (1, [None, 4])}), [None, 2])



def work_mem_trials(conn, physical, comparison=None, rows=8192):
    """Bounded session-local comparison, only called behind isolated CI guards.

    Compare baseline and one lower setting in ABBA order. EXPLAIN sort space
    is executor evidence, not RSS. Before/after cgroup samples miss query peaks.
    """
    setting, unit = conn.execute(
        "SELECT setting,unit FROM pg_settings WHERE name='work_mem'").fetchone()
    original = int(setting)
    if unit != "kB" or not 128 <= original <= 16384:
        return {"status": "unavailable", "reason": "unsupported-baseline"}
    baseline, candidate = comparison or (original, max(64, original // 2))
    if not (64 <= candidate < baseline <= 16384 and rows in (4096, 8192)):
        raise ValueError("unapproved isolated workload or setting")
    query = ("SELECT md5(string_agg(v, ',')) FROM "
             "(SELECT repeat(md5(i::text),8) AS v "
             f"FROM generate_series(1,{rows}) i ORDER BY v) sorted")
    observations, digests = [], []
    for kb in (baseline, candidate, candidate, baseline):
        with conn.transaction():
            conn.execute("SELECT set_config('work_mem',%s,true)", (str(kb) + "kB",))
            conn.execute("SET LOCAL max_parallel_workers_per_gather=0")
            conn.execute("SET LOCAL jit=off")
            actual = int(conn.execute(
                "SELECT setting FROM pg_settings WHERE name='work_mem'").fetchone()[0])
            if actual != kb:
                raise AssertionError("work_mem not applied")
            before = physical()
            digest = conn.execute(query).fetchone()[0]
            plan = conn.execute("EXPLAIN (ANALYZE, BUFFERS, TIMING OFF, FORMAT JSON) "
                                + query).fetchone()[0][0]
            after = physical()
            root = plan["Plan"]
            todo, sorts = [root], []
            while todo:
                node = todo.pop()
                if node.get("Node Type") == "Sort":
                    sorts.append({"spaceType": node.get("Sort Space Type"),
                                  "spaceKiB": node.get("Sort Space Used"),
                                  "method": node.get("Sort Method")})
                todo.extend(node.get("Plans", []))
            digests.append(digest)
            observations.append(dict(workMemKiB=actual, sorts=sorts,
                                     executionMs=plan.get("Execution Time"),
                                     tempReadBlocks=root.get("Temp Read Blocks"),
                                     tempWrittenBlocks=root.get("Temp Written Blocks"),
                                     cgroupBefore=before or None, cgroupAfter=after or None))
    if len(set(digests)) != 1 or not isinstance(digests[0], str) or len(digests[0]) != 32:
        raise AssertionError("different deterministic query result")
    restored = int(conn.execute(
        "SELECT setting FROM pg_settings WHERE name='work_mem'").fetchone()[0])
    if restored != original:
        raise AssertionError("session setting not restored")
    complete = all(o["sorts"] and all(s["spaceType"] in ("Memory", "Disk") and
                   isinstance(s["spaceKiB"], (int, float)) for s in o["sorts"])
                   for o in observations)
    return dict(status="observed" if complete else "partial",
                baselineKiB=baseline, candidateKiB=candidate,
                originalSettingKiB=original, workloadRows=rows,
                resultParity=True, settingRestored=True, observations=observations,
                scope="isolated-ci-session-setting-not-production",
                physicalPeakObserved=False, recommendation=None)



def bracketed_current(samples, start_ns, end_ns):
    """Samples entirely inside a measured statement; never infer a true peak."""
    if type(start_ns) is not int or type(end_ns) is not int or end_ns <= start_ns:
        return []
    return [s["current"] for s in samples if isinstance(s, dict)
            and all(type(s.get(k)) is int for k in
                    ("sampledFromUnixNs", "sampledToUnixNs", "current"))
            and start_ns <= s["sampledFromUnixNs"] <= s["sampledToUnixNs"] <= end_ns
            and s["current"] >= 0]


def current_only_snapshot(read_current, clock=time.time_ns):
    """Timestamp a single cgroup-v2 memory.current read, not a true peak."""
    start = clock()
    raw = read_current()
    end = clock()
    if (not isinstance(raw, str) or not re.fullmatch(r"[0-9]+", raw.strip())
            or end < start):
        return {}
    return dict(current=int(raw.strip()), sampledFromUnixNs=start,
                sampledToUnixNs=end)


def maintenance_mem_trials(conn, physical, stats, schema, current_only):
    """One bounded CI-only ABBA CREATE INDEX comparison at Render's reference.

    The enclosing test already verifies the private PG18 service and DSN.
    No server settings, production input or forced cache eviction. Each trial
    rebuilds the same index on the same synthetic rows; interval I/O is not
    per-query attribution. A sampled maximum is only a lower bound, not RSS
    of the index builder or the true peak.
    """
    if not re.fullmatch(r"ram_proof_[0-9a-f]{32}", schema):
        raise ValueError("unexpected isolated schema")
    original, unit = conn.execute(
        "SELECT setting,unit FROM pg_settings WHERE name='maintenance_work_mem'").fetchone()
    if unit != "kB":
        return {"status": "unavailable", "reason": "unsupported-unit"}
    original = int(original)
    table = schema + ".maintenance_trial"
    index = schema + ".maintenance_trial_idx"
    conn.execute("CREATE TABLE " + table + " (id integer NOT NULL, payload text NOT NULL)")
    try:
        # Fixed bounded input: 16,384 x 512-character keys plus row overhead.
        conn.execute("INSERT INTO " + table + " SELECT i, repeat(md5(i::text),16)"
                     " FROM generate_series(1,16384) i")
        conn.execute("ANALYZE " + table)
        digest_sql = ("SELECT count(*), md5(string_agg(id::text, ',' ORDER BY payload,id))"
                      " FROM " + table)
        expected = conn.execute(digest_sql).fetchone()
        if expected[0] != 16384 or not isinstance(expected[1], str) or len(expected[1]) != 32:
            raise AssertionError("synthetic reference result invalid")
        observations = []
        for kb in (16384, 8192, 8192, 16384):
            conn.execute("SELECT pg_stat_force_next_flush()")
            counters_before = stats(conn)
            before = physical()
            samples, failures = [], []
            stop = threading.Event()
            begin = threading.Event()
            def observe():
                if not begin.wait(2) or stop.is_set():
                    return
                # At most four snapshots; no extra DB connections or writes.
                for _ in range(4):
                    if stop.is_set():
                        break
                    try:
                        # The full snapshot takes three Docker execs (~100ms).
                        # Read only memory.current for within-statement samples;
                        # the full component/PSI/event snapshots bracket the build.
                        value = current_only()
                        if value:
                            samples.append(value)
                    except Exception as exc:
                        failures.append(type(exc).__name__)
                        break
                    if stop.wait(0.025):
                        break
            with conn.transaction():
                conn.execute("SELECT set_config('maintenance_work_mem',%s,true)", (str(kb) + "kB",))
                conn.execute("SET LOCAL max_parallel_maintenance_workers=0")
                actual = int(conn.execute(
                    "SELECT setting FROM pg_settings WHERE name='maintenance_work_mem'").fetchone()[0])
                if actual != kb:
                    raise AssertionError("maintenance_work_mem not applied")
                worker = threading.Thread(target=observe, daemon=True)
                worker.start()
                start_wall = time.time_ns()
                start_mono = time.monotonic_ns()
                begin.set()
                try:
                    conn.execute("CREATE INDEX maintenance_trial_idx ON " + table + " (payload,id)")
                finally:
                    end_mono = time.monotonic_ns()
                    end_wall = time.time_ns()
                    stop.set()
                    worker.join(20)
                if worker.is_alive():
                    raise AssertionError("bounded cgroup observation did not finish")
            after = physical()
            conn.execute("SELECT pg_stat_force_next_flush()")
            counters_after = stats(conn)
            restored = int(conn.execute(
                "SELECT setting FROM pg_settings WHERE name='maintenance_work_mem'").fetchone()[0])
            if restored != original:
                raise AssertionError("maintenance setting not restored")
            valid, size = conn.execute(
                "SELECT indisvalid,pg_relation_size(indexrelid) FROM pg_index"
                " WHERE indexrelid=to_regclass(%s)", (index,)).fetchone()
            if not valid or size <= 0 or conn.execute(digest_sql).fetchone() != expected:
                raise AssertionError("index or deterministic result differs")
            inside = bracketed_current(samples, start_wall, end_wall)
            observations.append(dict(maintenanceWorkMemKiB=actual,
                buildMs=(end_mono-start_mono)/1e6, indexBytes=size,
                resultParity=True, settingRestored=True,
                cgroupBefore=before or None, cgroupAfter=after or None,
                withinBuildSampleCount=len(inside),
                observedPeakLowerBoundBytes=max(inside) if inside else None,
                physicalPeakObserved=False, samplingErrors=len(failures),
                ioIntervalDelta=stable_delta(counters_before["io"], counters_after["io"]),
                walIntervalDelta=stable_delta(counters_before["wal"], counters_after["wal"])))
            conn.execute("DROP INDEX " + index)
        return dict(status="observed", scope="isolated-ci-session-setting-not-production",
                    workloadRows=16384, baselineKiB=16384, candidateKiB=8192,
                    repetitionsPerSetting=2, originalSettingKiB=original,
                    observations=observations, resultParity=True, settingRestored=True,
                    physicalPeakObserved=False, recommendation=None)
    finally:
        conn.execute("DROP TABLE IF EXISTS " + table)


@unittest.skipUnless(os.environ.get("GITHUB_ACTIONS") == "true"
                     and os.environ.get("BOB_TEST_DATABASE_URL"),
                     "isolated PostgreSQL CI only")
class IsolatedRamMechanismTests(unittest.TestCase):
    def test_synthetic_mechanisms(self):
        import psycopg
        from psycopg.conninfo import conninfo_to_dict
        import ram_detective
        dsn = os.environ["BOB_TEST_DATABASE_URL"]
        self.assertNotEqual(dsn, os.environ.get("DATABASE_URL"))
        cfg = conninfo_to_dict(dsn)
        # Fail closed before connecting: only the existing CI service.
        if (cfg.get("host") not in ("localhost", "127.0.0.1", "postgres")
                or cfg.get("hostaddr") not in (None, "", "127.0.0.1")
                or cfg.get("port", "5432") != "5432"
                or cfg.get("dbname") != "bob_auth_test"
                or cfg.get("service") or cfg.get("passfile")):
            self.skipTest("CI database identity not independently established")
        def docker(*args):
            return subprocess.check_output(["docker", *args], text=True,
                                           timeout=5, stderr=subprocess.DEVNULL)
        try:
            ids = docker("ps", "--filter", "ancestor=postgres:18-alpine",
                         "--format", "{{.ID}}").split()
            if len(ids) != 1 or not re.fullmatch(r"[0-9a-f]{12,64}", ids[0]):
                self.skipTest("unique isolated postgres container unavailable")
            cid = ids[0]
            # Match both endpoint and test database in the service container.
            ports = docker("port", cid, "5432/tcp")
            if not re.search(r":5432\s*$", ports, re.M):
                self.skipTest("test service port not verified")
            name = docker("exec", cid, "printenv", "POSTGRES_DB").strip()
            if name != "bob_auth_test":
                self.skipTest("test container identity mismatch")
            cgroup_mode = docker("inspect", "--format",
                                 "{{.HostConfig.CgroupnsMode}}", cid).strip()
        except (OSError, subprocess.SubprocessError):
            self.skipTest("isolated Docker service unavailable")

        def physical():
            # Read only the matched PostgreSQL service cgroup, never runner
            # memory. Missing cgroup v2 counters are unknown, not zero.
            try:
                # Private cgroup namespace is required to rule out reading
                # the host root. Otherwise explicitly report missing coverage.
                if cgroup_mode != "private":
                    return {}
                t0 = time.time_ns()
                raw = docker("exec", cid, "sh", "-c",
                             "cat /sys/fs/cgroup/memory.stat && "
                             "printf '\\n--CURRENT--\\n' && "
                             "cat /sys/fs/cgroup/memory.current")
                stat, cur = raw.split("\n--CURRENT--\n", 1)
                try:
                    pressure = pressure_totals(docker("exec", cid, "cat",
                                                      "/sys/fs/cgroup/memory.pressure"))
                except (OSError, subprocess.SubprocessError, ValueError):
                    pressure = {}
                try:
                    events = memory_events(docker("exec", cid, "cat",
                                                  "/sys/fs/cgroup/memory.events"))
                except (OSError, subprocess.SubprocessError, ValueError):
                    events = {}
                return dict(cgroup_snapshot(stat, cur),
                            pressureTotalUs=pressure or None,
                            memoryEvents=events or None,
                            sampledFromUnixNs=t0, sampledToUnixNs=time.time_ns())
            except (OSError, subprocess.SubprocessError, ValueError):
                return {}

        def current_only():
            if cgroup_mode != "private":
                return {}
            return current_only_snapshot(
                lambda: docker("exec", cid, "cat", "/sys/fs/cgroup/memory.current"))

        def stats(conn):
            io = {tuple(row[:3]): (row[3], list(row[4:]))
                  for row in conn.execute(
                    "SELECT backend_type,object,context,stats_reset,"
                    "read_bytes,write_bytes,evictions FROM pg_stat_io").fetchall()}
            wal = conn.execute("SELECT stats_reset,wal_bytes FROM pg_stat_wal").fetchone()
            return {"io": io, "wal": {"wal": (wal[0], [wal[1]])}}

        phases = []
        sleeping_backend_bytes = None
        schema = "ram_proof_" + uuid.uuid4().hex
        ext_created = False
        thread = None
        errors = []
        def sample(conn, phase):
            conn.execute("SELECT pg_stat_clear_snapshot()")
            cache = ram_detective.buffer_cache_once(conn)
            logical = {k:cache.get(k) for k in
                            ("status","buffersUsed","buffersUnused","buffersDirty",
                             "blockSizeBytes","usedBufferBytes")}
            logical["workBackendContexts"] = ram_detective.memory_details(conn)["observerContexts"]
            phases.append((phase, physical(), stats(conn), logical))
        with psycopg.connect(dsn, autocommit=True, connect_timeout=3) as conn:
            self.assertEqual(conn.info.server_version // 10000, 18)
            self.assertEqual(conn.execute("SELECT current_database()").fetchone()[0],
                             "bob_auth_test")
            conn.execute("SET statement_timeout='5s'")
            conn.execute("SET lock_timeout='500ms'")
            existed = conn.execute("SELECT EXISTS(SELECT 1 FROM pg_extension "
                                   "WHERE extname='pg_buffercache')").fetchone()[0]
            try:
                if not existed:
                    conn.execute("CREATE EXTENSION pg_buffercache")
                    ext_created = True
                conn.execute("CREATE SCHEMA " + schema)
                conn.execute("CREATE TABLE " + schema + ".payload "
                             "(id int PRIMARY KEY, value jsonb)")
                sample(conn, "baseline")
                # ~2 MiB of synthetic uncompressible-ish values. No production
                # data, unlimited loop, artificial memory pressure or eviction.
                conn.execute("INSERT INTO " + schema + ".payload "
                             "SELECT i, jsonb_build_object('data',"
                             "(SELECT string_agg(md5(i::text || ':' || j::text),'') "
                             "FROM generate_series(1,128) j)) "
                             "FROM generate_series(1,512) i")
                conn.execute("SELECT pg_stat_force_next_flush()")
                sample(conn, "jsonb_insert")
                conn.execute("UPDATE " + schema + ".payload SET value="
                             "jsonb_set(value,'{revision}','1'::jsonb)")
                conn.execute("SELECT pg_stat_force_next_flush()")
                sample(conn, "jsonb_update")
                conn.execute("VACUUM (ANALYZE) " + schema + ".payload")
                sample(conn, "vacuum_end")
                conn.execute("SELECT sum(length(value->>'data')) FROM " +
                             schema + ".payload").fetchone()
                conn.execute("SELECT pg_stat_force_next_flush()")
                sample(conn, "read_end")

                # One bounded backend lifetime, observed during a natural
                # pg_sleep after an aggregate. No assertion of memory direction.
                ready = threading.Event()
                holder = {}
                def workload():
                    try:
                        with psycopg.connect(dsn, autocommit=True,
                                             connect_timeout=3) as worker:
                            worker.execute("SET statement_timeout='5s'")
                            holder["pid"] = worker.info.backend_pid
                            ready.set()
                            worker.execute(
                                "WITH held AS MATERIALIZED (SELECT "
                                "string_agg(md5(i::text),'') AS payload FROM "
                                "generate_series(1,65536) i) "
                                "SELECT octet_length(payload), pg_sleep(2) FROM held").fetchone()
                    except Exception as exc:
                        errors.append(type(exc).__name__)
                        ready.set()
                thread = threading.Thread(target=workload, daemon=True)
                thread.start()
                self.assertTrue(ready.wait(4))
                seen = False
                until = time.monotonic() + 2
                while "pid" in holder and time.monotonic() < until:
                    row = conn.execute(
                        "SELECT wait_event FROM pg_stat_activity WHERE pid=%s",
                        (holder["pid"],)).fetchone()
                    if row and row[0] == "PgSleep":
                        # Capture cgroup before expensive SQL/log processing.
                        phys = physical()
                        try:
                            resident = process_bytes(docker(
                                "exec", "--user", "postgres", cid, "cat",
                                f"/proc/{int(holder['pid'])}/smaps_rollup"))
                        except (OSError, subprocess.SubprocessError, ValueError):
                            resident = {}
                        after = conn.execute(
                            "SELECT wait_event FROM pg_stat_activity WHERE pid=%s",
                            (holder["pid"],)).fetchone()
                        # Do not label this as a within-query measurement
                        # unless it is bracketed by confirmed PgSleep.
                        if after and after[0] == "PgSleep":
                            sleeping_backend_bytes = resident or None
                            phases.append(("backend_sleep", phys, stats(conn), {}))
                            seen = True
                        break
                    time.sleep(0.05)
                thread.join(8)
                self.assertFalse(thread.is_alive(), "bounded backend failed to finish")
                self.assertFalse(errors, errors)
                sample(conn, "backend_closed")
                self.assertTrue(all(x[3].get("status") == "observed"
                                    for x in phases if x[0] != "backend_sleep"))
                setting_trials = work_mem_trials(conn, physical)
                render_reference_trials = [work_mem_trials(conn, physical, (1654, 827), rows)
                                           for rows in (4096, 8192)]
                maintenance_trials = maintenance_mem_trials(conn, physical, stats, schema, current_only)
            finally:
                if thread is not None and thread.is_alive():
                    thread.join(8)
                conn.execute("DROP SCHEMA IF EXISTS " + schema + " CASCADE")
                if ext_created:
                    conn.execute("DROP EXTENSION pg_buffercache")
        # Values only; never identities/DSNs/queries or instance details.
        results = []
        prior = None
        for phase, phys, counters, cache in phases:
            item = {"phase":phase,"cgroup":phys or None,"logicalCache":cache or None}
            if prior:
                item["ioDeltaReadWriteBytesEvictions"] = stable_delta(
                    prior[2]["io"], counters["io"])
                item["walDeltaBytes"] = stable_delta(prior[2]["wal"], counters["wal"])
            results.append(item)
            prior = (phase,phys,counters,cache)
        print("BOB_RAM_ISOLATED_MECHANISM_PROOF " + json.dumps({
            "scope":"isolated-ci-not-production-causality",
            "status":"passed", "server_major":18, "backendSleepObserved":seen,
            "sleepingBackendBytes":sleeping_backend_bytes,
            "hostCoverageStatus":"observed" if all(x[1] for x in phases) else "partial-or-unavailable",
            "cgroupCoverage":sum(bool(x[1]) for x in phases),
            "phases":results}, separators=(",",":"), allow_nan=False), flush=True)
        print("BOB_RAM_WORK_MEM_COMPARISON " + json.dumps(setting_trials,
              separators=(",",":"), allow_nan=False), flush=True)
        print("BOB_RAM_RENDER_REFERENCE_WORK_MEM " + json.dumps(render_reference_trials,
              separators=(",",":"), allow_nan=False), flush=True)
        print("BOB_RAM_RENDER_REFERENCE_MAINTENANCE_MEM " + json.dumps(maintenance_trials,
              separators=(",",":"), allow_nan=False), flush=True)
