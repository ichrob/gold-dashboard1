"""Public aggregate PAPER heartbeat, intentionally without ISINs or account details.

A successful HTTP request is NOT proof that paper observations advanced.
This reports all currently due durable account check timestamps from PostgreSQL.
"""
import math
import time

import background_push
import paper_portfolios
import paper_research_transition as transition


def read_controls(conn, profiles):
    """One statement, one MVCC snapshot, no complete account JSON transfer."""
    if not profiles:
        return {}
    parts=[]
    for profile in profiles:
        tables=paper_portfolios.names(profile)
        control=tables["bob_paper_control"]
        cases=tables["bob_paper_cases"]
        unsettled=(f"CASE WHEN payload->>\'status\'=\'completed\' THEN "
                   f"EXISTS(SELECT 1 FROM {cases} WHERE closed_at IS NULL LIMIT 1) "
                   "ELSE NULL END" if profile in transition.COMPLETED_LEGACY else "NULL::boolean")
        parts.append(f"""SELECT %s::text AS profile,
            jsonb_build_object(\'portfolio\',payload->\'portfolio\',\'status\',payload->\'status\',
                \'enabled\',payload->\'enabled\',\'activeCase\',payload->\'activeCase\',
                \'retiredAt\',payload->\'retiredAt\',\'endAt\',payload->\'endAt\',
                \'startAt\',payload->\'startAt\',\'checkedAt\',payload->\'checkedAt\') AS control,
            {unsettled} AS unsettled FROM {control} WHERE id=1""")
    rows=conn.execute(" UNION ALL ".join(parts),tuple(profiles)).fetchall()
    result={}
    for profile,payload,unsettled in rows:
        if profile not in profiles or profile in result or not isinstance(payload,dict):
            raise ValueError("invalid paper heartbeat projection")
        result[profile]=(payload,unsettled)
    return result


def snapshot(conn, now_ms=None):
    now_ms = int(time.time()*1000) if now_ms is None else now_ms
    phase = background_push.degiro_session(now_ms)
    checked = 0
    ages = []
    terminal = 0
    # A future-dated relaunch does not count as missing before its declared
    # first trading session. After the start, every new account is required.
    # SQL identifiers remain code-owned allowlisted profile names.
    active_profiles = [profile for profile, policy in paper_portfolios.POLICIES.items()
                       if not policy.get('start_at') or now_ms >= policy['start_at']]
    controls=read_controls(conn,active_profiles)
    for profile in active_profiles:
        payload,unsettled=controls.get(profile,({},None))
        policy=paper_portfolios.POLICIES[profile]
        if transition.completed_candidate(payload,policy,now_ms) and unsettled is False:
            terminal+=1
            continue
        value = payload.get("checkedAt")
        if type(value) in (int, float) and math.isfinite(value) and 0 < value <= now_ms:
            checked += 1
            ages.append((now_ms-value)/1000)
    # Initial market opening is allowed time to complete first fetch / cold-start.
    # At other times, a status of "ok" requires ALL active durable ledgers to advance.
    owner_paused = __import__('os').environ.get('BOB_SIMULATION_PAUSED') == '1'
    if owner_paused or phase != "trading":
        state = "paused"
    elif checked == len(active_profiles)-terminal and (not ages or max(ages) <= 300):
        state = "ok"
    else:
        from datetime import datetime
        from zoneinfo import ZoneInfo
        local = datetime.fromtimestamp(now_ms/1000, ZoneInfo("Europe/Zurich"))
        minutes = local.hour*60+local.minute
        state = "warming" if minutes < 8*60+10 else "degraded"
    return {"state": state, "sessionMode": phase,
            "pauseReason": ("owner-storage-pause" if owner_paused else "outside-user-trading-window-not-broker-market-closed") if state == "paused" else None,
            "accountsTotal": len(active_profiles)-terminal,
            "accountsCompletedPreserved":terminal,
            "accountsConfiguredDue":len(active_profiles),
            "accountsChecked": checked,
            "maxCheckAgeSeconds": round(max(ages)) if ages else None,
            "realOrders": False,
            "scope": "paper-account-heartbeat-not-quote-quality"}
