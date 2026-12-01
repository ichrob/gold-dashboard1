"""Private MCP reports plus separately consented synthetic push testing.

Legacy service credentials remain product-read-only. Only an explicit OAuth
bob:push:test grant can schedule a bounded TEST for an existing device.
No browser cookies, database port, arbitrary messages or trading tools.
"""
from concurrent.futures import Future
import base64
import json
import os
import hmac
import threading
import time
from bob_oauth_store import ORIGIN, SCOPE, DIAGNOSTICS_SCOPE

PROTOCOL = "2025-03-26"
_MAX_RESULT_BYTES = 200_000
# Building the complete cross-service snapshot is memory-intensive. The HTTP
# server is threaded, so overlapping focused reads must share one bounded
# snapshot build instead of multiplying the same transient allocations.
_DIAGNOSTICS_LOCK = threading.Lock()


_IN_FLIGHT = {}
_IN_FLIGHT_LOCK = threading.Lock()


def _focused_diagnostics(reader, focus):
    from bob_diagnostics import bounded_report, focused_report
    key = (reader, focus)
    with _IN_FLIGHT_LOCK:
        job = _IN_FLIGHT.get(key)
        leader = job is None
        if leader:
            job = _IN_FLIGHT[key] = Future()
    if not leader:
        return job.result()
    try:
        with _DIAGNOSTICS_LOCK:
            full = _read_diagnostics_with_memory(reader, focus)
            result = bounded_report(focused_report(full, focus), _MAX_RESULT_BYTES)
        job.set_result(result)
        return result
    except BaseException as exc:
        job.set_exception(exc)
        raise
    finally:
        with _IN_FLIGHT_LOCK:
            del _IN_FLIGHT[key]


def _diagnostics_memory_value(sample, key):
    value = sample.get(key) if isinstance(sample, dict) else None
    return value if type(value) in (int, float) else None


def _read_diagnostics_with_memory(reader, focus):
    """Measure only aggregate memory around one serialized full snapshot.

    This deliberately records no request payloads, report fields, identifiers,
    credentials, market data or object samples. Instrumentation is best effort
    and must never alter the reader's result or exception.
    """
    started = time.monotonic()
    try:
        from memory_watch import snapshot
        before = snapshot()
    except Exception:
        before = {}
    ok = False
    try:
        result = reader()
        ok = True
        return result
    finally:
        try:
            from memory_watch import snapshot
            after = snapshot()
        except Exception:
            after = {}
        try:
            event = {
                "focus": focus,
                "status": "ok" if ok else "error",
                "durationMs": round((time.monotonic() - started) * 1000),
            }
            for key, label in (("parentMiB", "ParentMiB"),
                               ("containerMiB", "ContainerMiB"),
                               ("pythonAllocatedBlocks", "PythonAllocatedBlocks")):
                before_value = _diagnostics_memory_value(before, key)
                after_value = _diagnostics_memory_value(after, key)
                event["before" + label] = before_value
                event["after" + label] = after_value
                event["delta" + label] = (round(after_value - before_value, 1)
                                               if before_value is not None and after_value is not None
                                               else None)
            print("BOB_DIAGNOSTICS_MEMORY " + json.dumps(
                event, separators=(",", ":"), allow_nan=False), flush=True)
        except Exception:
            pass


_TOOL_NAMES = ("bob_product_audit", "bob_product_gaps")


def service_authenticated(headers):
    """Independent machine identity: never accepted by the browser login layer."""
    expected=os.environ.get('BOB_MCP_SERVICE_TOKEN','')
    authorization=headers.get('Authorization','')
    if len(expected)<32 or len(authorization)>4096:
        return False
    if authorization.startswith('Bearer '):
        candidate=authorization[7:]
    elif authorization.startswith('Basic '):
        try:
            user,candidate=base64.b64decode(authorization[6:],validate=True).decode().split(':',1)
        except (ValueError,UnicodeError):return False
        if user!='bob-readonly':return False
    else:return False
    return hmac.compare_digest(candidate.encode(),expected.encode())



def tool_definitions(diagnostics=False, products=True, remote_push=False, remote_phone=False, remote_termux=False):
    result = [
        {
            "name": "bob_product_audit",
            "description": "Read the current private DEGIRO screenshot product audit; contains exact ISINs, missing proof codes, issuer sources and original timestamps. Read-only, never an order or trading permission.",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
        },
        {
            "name": "bob_product_gaps",
            "description": "Summarize missing product proof fields by ISIN with original audit status and source; never claim freshness or trade approval.",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
        },
    ]
    if not products:
        result = []
    if diagnostics:
        result.append({
            "name": "bob_diagnostics",
            "description": "Read operational diagnostics: cached market inputs and timestamps, background workers, paper simulation heartbeat, push monitor counts, research and problem index. Missing or stale observations are not healthy. No orders, mutations, raw logs or credentials.",
            "inputSchema": {"type":"object", "properties":{
                "focus":{"type":"string","enum":["overview","simulation","trades","signals",
                                                "sources","research","repairs","mobile","products","storage"],
                         "description":"Optional fixed read-only diagnostic section. Omit for overview."}},
                "additionalProperties":False},
            "annotations": {"readOnlyHint":True, "destructiveHint":False, "idempotentHint":True, "openWorldHint":False},
        })
    if diagnostics:
        from bob_gemini_diagnostics import VIEWS
        result.extend([
            {"name": "bob_diagnostics_view",
             "description": "Read one fixed, paged section of an existing sanitized diagnostic snapshot. No orders, source fabrication, mutations, or new database permissions.",
             "inputSchema": {"type": "object", "properties": {
                 "view": {"type": "string", "enum": sorted(VIEWS)},
                 "page": {"type": "integer", "minimum": 0, "maximum": 20},
                 "pageSize": {"type": "integer", "minimum": 1, "maximum": 5}},
                 "required": ["view"], "additionalProperties": False},
             "annotations": {"readOnlyHint": True, "destructiveHint": False,
                             "idempotentHint": True, "openWorldHint": False}},
            {"name": "bob_simulation_audit",
             "description": "Conservative independent health triage of already sanitized paper studies. Inconclusive cases and unknown profit remain unverified; no real orders or repairs.",
             "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
             "annotations": {"readOnlyHint": True, "destructiveHint": False,
                             "idempotentHint": True, "openWorldHint": False}},
        ])
    if diagnostics:
        result.append({
            "name":"bob_signal_history",
            "description":"Read original recorded signal decisions and early warnings for an explicit timezone-aware window (max 24h; default last 4h). Includes reasons, original timestamps and direction transitions; no orders, product approvals or proof of push delivery. Paginate using returned bounds and nextOffset; narrow window if scanTruncated.",
            "inputSchema":{"type":"object","properties":{
                "start":{"type":"string","description":"Inclusive ISO timestamp with timezone"},
                "end":{"type":"string","description":"Exclusive ISO timestamp with timezone"},
                "offset":{"type":"integer","minimum":0,"maximum":4999}},"additionalProperties":False},
            "annotations":{"readOnlyHint":True,"destructiveHint":False,"idempotentHint":True,"openWorldHint":False},
        })
        result.append({
            "name":"bob_push_history",
            "description":"Read redacted original push-provider attempts by explicit timezone-aware date window (up to 24 hours, within the seven-day best-effort journal). Separates synthetic TEST messages and non-test warnings; neither provider acceptance nor a non-TEST label proves handset display or market-event validity. Read-only, no credentials or notification contents.",
            "inputSchema":{"type":"object","properties":{
                "start":{"type":"string","description":"Inclusive ISO timestamp with timezone"},
                "end":{"type":"string","description":"Exclusive ISO timestamp with timezone"},
                "offset":{"type":"integer","minimum":0,"maximum":9900}},
                "additionalProperties":False},
            "annotations":{"readOnlyHint":True,"destructiveHint":False,"idempotentHint":True,"openWorldHint":False},
        })
    if remote_push:
        result.extend(__import__('remote_push').definitions())
    if remote_termux:result.extend(__import__('termux_maintenance').definitions())
    if remote_phone:result.extend(__import__('android_remote').definitions())
    for tool in result:
        # Antigravity CLI 1.5.3 currently exports "mcpTool.parameters"
        # instead of standard MCP "mcpTool.inputSchema" into its local
        # tool-schema cache (upstream antigravity-cli#368). Provide a
        # redundant, nonstandard alias for ONLY these two read-only tools;
        # all authorization and argument validation still use the regular
        # tool identity/scopes/inputSchema. Other clients continue seeing
        # the canonical inputSchema, and no mutating tools gain aliases.
        if tool['name'] in ('bob_product_gaps', 'bob_diagnostics',
                            'bob_diagnostics_view', 'bob_simulation_audit'):
            tool['parameters'] = dict(tool['inputSchema'])
        scope = DIAGNOSTICS_SCOPE if tool['name'] in ('bob_diagnostics', 'bob_diagnostics_view',
            'bob_simulation_audit', 'bob_signal_history', 'bob_push_history') else SCOPE
        if tool['name'] in __import__('remote_push').READ_TOOLS:scope=DIAGNOSTICS_SCOPE
        elif tool['name']=='bob_push_test':scope=__import__('remote_push').SCOPE
        if tool['name'] in __import__('android_remote').TOOLS:scope=__import__('android_remote').SCOPE
        if tool['name'] in __import__('termux_maintenance').TOOLS:scope=__import__('termux_maintenance').SCOPE
        schemes = [{"type": "oauth2", "scopes": [scope]}]
        tool['securitySchemes'] = schemes
        tool['_meta'] = {"securitySchemes": schemes}
    return result


def authorization_required(rid, required_scope, products, diagnostics):
    # Request the union of existing rights and the missing right. Only explicit
    # OAuth consent can issue a new grant; existing tokens are never upgraded.
    scopes = {required_scope}
    if products:
        scopes.add(SCOPE)
    if diagnostics:
        scopes.add(DIAGNOSTICS_SCOPE)
    challenge = (f'Bearer resource_metadata="{ORIGIN}/.well-known/oauth-protected-resource", '
                 f'error="insufficient_scope", scope="{" ".join(sorted(scopes))}"')
    return 200, {"jsonrpc": "2.0", "id": rid, "result": {
        "content": [{"type": "text", "text": "Authorize the explicitly requested additional permission to continue."}],
        "isError": True, "_meta": {"mcp/www_authenticate": [challenge]}}}


def gaps(report):
    if not isinstance(report, dict):
        return {"status": "unavailable", "total": None, "items": []}
    items = []
    for product in report.get("items", [])[:12]:
        if not isinstance(product, dict):
            continue
        items.append({k: product.get(k) for k in (
            "isin", "direction", "state", "missing", "messages", "source",
            "quoteSourceAt", "leverageSourceAt", "needsKiHelp",
            "autoRecovery", "tradeApproved", "issuerVenue", "venueAction")})
    return {k: report.get(k) for k in (
        "status", "lastCheckedAt", "listUploadedAt", "total", "incomplete",
        "needsHelp", "terminated", "excluded", "readOnly", "degiroConnected")} | {"items": items}


def error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id,
            "error": {"code": code, "message": message}}


def handle(request, report_reader, diagnostics_reader=None, products=True, signal_history_reader=None, push_history_reader=None, remote_push=False, push_reader=None, push_sender=None, remote_phone=False, phone_handler=None, research_reader=None, remote_termux=False, termux_handler=None, trade_reader=None, storage_reader=None, focused_readers=None):
    """Return (HTTP status, JSON-RPC result). Only tool calls read the database."""
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
        return 400, error(None, -32600, "Invalid Request")
    method = request.get("method")
    rid = request.get("id")
    if type(rid) not in (str, int) and rid is not None:
        return 400, error(None, -32600, "Invalid Request")
    if method == "notifications/initialized" and "id" not in request:
        return 202, None
    if "id" not in request:
        return 400, error(None, -32600, "Invalid Request")
    if method == "initialize":
        return 200, {"jsonrpc":"2.0","id":rid,"result":{
            "protocolVersion":PROTOCOL,
            "capabilities":{"tools":{"listChanged":False}},
            "serverInfo":{"name":"bob-private-audit","version":"1.0.0"}}}
    if method == "ping":
        return 200, {"jsonrpc":"2.0","id":rid,"result":{}}
    if method == "tools/list":
        return 200, {"jsonrpc":"2.0","id":rid,"result":{"tools":tool_definitions(diagnostics=True, remote_push=remote_push, remote_phone=remote_phone, remote_termux=remote_termux)}}
    if method != "tools/call":
        return 200, error(rid, -32601, "Method not found")
    params = request.get("params")
    if not isinstance(params, dict) or params.get("name") not in [t["name"] for t in tool_definitions(diagnostics=True, remote_push=remote_push, remote_phone=remote_phone, remote_termux=remote_termux)]:
        return 200, error(rid, -32602, "Invalid tool arguments")
    args=params.get("arguments", {})
    if params['name'] in __import__('termux_maintenance').TOOLS:
        import termux_maintenance as tm
        try:args=tm.arguments(params['name'],args)
        except ValueError:return 200,error(rid,-32602,'Invalid Termux task')
        if termux_handler is None:return authorization_required(rid,tm.SCOPE,products,diagnostics_reader is not None)
        data=termux_handler(params['name'],args)
        return 200,{'jsonrpc':'2.0','id':rid,'result':{'content':[{'type':'text','text':json.dumps(data)}],'isError':False}}
    if params['name'] in __import__('android_remote').TOOLS:
        import android_remote as ar
        try:args=ar.arguments(params['name'],args)
        except ValueError:return 200,error(rid,-32602,'Invalid phone command')
        if phone_handler is None:return authorization_required(rid,ar.SCOPE,products,diagnostics_reader is not None)
        data=phone_handler(params['name'],args)
        return 200,{'jsonrpc':'2.0','id':rid,'result':{'content':[{'type':'text','text':json.dumps(data)}],'isError':False}}
    if params['name'] in __import__('remote_push').TOOLS:
        import remote_push as rp
        try:args=rp.arguments(params['name'],args)
        except ValueError:return 200,error(rid,-32602,'Invalid remote push arguments')
        scope=rp.SCOPE if params['name']=='bob_push_test' else DIAGNOSTICS_SCOPE
        callback=push_sender if params['name']=='bob_push_test' else push_reader
        if callback is None:return authorization_required(rid,scope,products,diagnostics_reader is not None)
        data=callback(params['name'],args)
        return 200,{'jsonrpc':'2.0','id':rid,'result':{'content':[{'type':'text','text':json.dumps(data)}],'isError':False}}
    if params["name"] == "bob_signal_history":
        try:
            from signal_history import arguments
            args=arguments(args)
        except (ValueError, TypeError, OverflowError):
            return 200, error(rid, -32602, "Invalid signal history window or offset")
    elif params["name"] == "bob_push_history":
        try:
            from push_delivery_history import arguments
            args = arguments(args)
        except (ValueError, TypeError, OverflowError):
            return 200, error(rid, -32602, "Invalid push history window or offset")
    elif params["name"] == "bob_diagnostics":
        from bob_diagnostics import DIAGNOSTIC_FOCUS
        if (not isinstance(args,dict) or set(args) - {"focus"} or
                type(args.get("focus", "overview")) is not str or
                args.get("focus","overview") not in DIAGNOSTIC_FOCUS):
            return 200, error(rid, -32602, "Invalid diagnostic focus")
    elif params["name"] == "bob_diagnostics_view":
        from bob_gemini_diagnostics import validate_view
        try:
            validate_view(args)
        except ValueError:
            return 200, error(rid, -32602, "Invalid diagnostic view")
    elif params["name"] == "bob_simulation_audit":
        if args != {}:
            return 200, error(rid, -32602, "Invalid simulation audit arguments")
    elif args != {}:
        return 200, error(rid, -32602, "Invalid tool arguments")
    required_scope = DIAGNOSTICS_SCOPE if params["name"] in (
        "bob_diagnostics", "bob_diagnostics_view", "bob_simulation_audit",
        "bob_signal_history", "bob_push_history") else SCOPE
    if (required_scope == DIAGNOSTICS_SCOPE and diagnostics_reader is None) or (required_scope == SCOPE and not products):
        return authorization_required(rid, required_scope, products, diagnostics_reader is not None)
    if params["name"] == "bob_signal_history":
        data = signal_history_reader(args) if signal_history_reader else {"status":"unavailable","readOnly":True}
    elif params["name"] == "bob_push_history":
        data = push_history_reader(args) if push_history_reader else {"status":"unavailable","readOnly":True}
    elif params["name"] in ("bob_diagnostics_view", "bob_simulation_audit"):
        from bob_gemini_diagnostics import project_view, simulation_audit
        # Same bounded, serialized snapshot as the existing diagnostics tool.
        # No extra concurrent DB snapshots or independent repair activity.
        with _DIAGNOSTICS_LOCK:
            full_report = _read_diagnostics_with_memory(
                diagnostics_reader,
                "diagnostics-view" if params["name"] == "bob_diagnostics_view" else "simulation-audit")
        data = (project_view(full_report, args) if params["name"] == "bob_diagnostics_view"
                else simulation_audit(full_report))
    elif params["name"] == "bob_diagnostics":
        reader = (focused_readers or {}).get(args.get("focus"), diagnostics_reader)
        if args.get('focus') == 'research' and research_reader is not None:
            reader = research_reader
        elif args.get('focus') == 'trades' and trade_reader is not None:
            reader = trade_reader
        elif args.get('focus') == 'storage' and storage_reader is not None:
            reader = storage_reader
        data = _focused_diagnostics(reader, args.get("focus", "overview"))
    else:
        report = report_reader()
        data = report if params["name"] == "bob_product_audit" else gaps(report)
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if len(payload.encode("utf-8")) > _MAX_RESULT_BYTES:
        return 200, {"jsonrpc":"2.0","id":rid,"result":{"content":[
            {"type":"text","text":"Private report too large; use Bob's authenticated app."}],
            "isError":True}}
    return 200, {"jsonrpc":"2.0","id":rid,"result":{"content":[{"type":"text","text":payload}],
        "isError":False}}
