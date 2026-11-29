"""Single-account OAuth authorization-code/PKCE state, behind internal RPC only.

Opaque credentials are stored as SHA-256 digests. The transaction lock makes
code consumption and refresh rotation atomic across processes and deployments.
"""
import base64
import hashlib
import hmac
import json
import re
import secrets
import time

ORIGIN = 'https://bob-private-scanner.onrender.com'
RESOURCE = ORIGIN + '/mcp'
SCOPE = 'bob:products:read'
DIAGNOSTICS_SCOPE = 'bob:diagnostics:read'
PUSH_TEST_SCOPE = 'bob:push:test'
PHONE_SCOPE = 'bob:phone:control'
TERMUX_SCOPE = 'bob:termux:execute'

def valid_scope(value):
    return isinstance(value, str) and bool(value.split()) and set(value.split()) <= {SCOPE, DIAGNOSTICS_SCOPE, PUSH_TEST_SCOPE, PHONE_SCOPE, TERMUX_SCOPE}

REDIRECT = 'https://chatgpt.com/connector_platform_oauth_redirect'
# Gemini CLI supports a pinned local OAuth callback. The normal Gemini chat
# app cannot use this callback, and registration alone grants NO private access.
# Keep this exact (never wildcard/variable-port) for audited user consent.
GEMINI_REDIRECT = 'http://localhost:8765/oauth/callback'
# Official Antigravity CLI's documented OAuth callback. No dynamic host, path,
# port, query or wildcard is accepted. Registration alone grants no access.
ANTIGRAVITY_REDIRECT = 'https://antigravity.google/oauth-callback'
GEMINI_READ_SCOPES = frozenset((SCOPE, DIAGNOSTICS_SCOPE))
GOOGLE_READ_REDIRECTS = frozenset((GEMINI_REDIRECT, ANTIGRAVITY_REDIRECT))
ACCESS_TTL = 3600
# Allow a mobile browser -> Termux handoff without weakening PKCE or single use.
# Remain below the OAuth 2.0 ten-minute maximum recommendation.
CODE_TTL = 8 * 60
GRANT_TTL = 28 * 86400


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def secret(prefix=''):
    return prefix + secrets.token_urlsafe(32)


def challenge(verifier):
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()


def init(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS bob_oauth (account TEXT PRIMARY KEY, state JSONB NOT NULL DEFAULT '{}'::jsonb)")


def transition(state, action, p, now=None):
    now = time.time() if now is None else now
    for kind in ('clients', 'pending', 'codes', 'grants', 'access', 'refresh'):
        state.setdefault(kind, {})
    for kind in ('pending', 'codes', 'grants', 'access', 'refresh'):
        state[kind] = {k:v for k,v in state[kind].items() if v['expires'] > now}
    clients, pending, codes, grants, access, refresh = (state[k] for k in ('clients','pending','codes','grants','access','refresh'))

    def error(code='invalid_request'):
        return {'error':code}

    def mint(gid):
        grant = grants[gid]
        # Keep storage bounded even if a malicious client refreshes continuously.
        if len(refresh) >= 2048:
            return error('temporarily_unavailable')
        at, rt = secret('boa_'), secret('bor_')
        expires = min(now + ACCESS_TTL, grant['expires'])
        access[digest(at)] = {'grant':gid, 'expires':expires}
        refresh[digest(rt)] = {'grant':gid, 'expires':grant['expires'], 'used':False}
        return {'access_token':at, 'refresh_token':rt, 'token_type':'Bearer',
                'expires_in':int(expires-now), 'scope':grant.get('scope', SCOPE)}

    if action == 'register':
        redirect_uris = p.get('redirect_uris')
        if (redirect_uris not in ([REDIRECT], [GEMINI_REDIRECT], [ANTIGRAVITY_REDIRECT])
                or p.get('token_endpoint_auth_method','none') != 'none'
                or set(p.get('grant_types',['authorization_code','refresh_token'])) != {'authorization_code','refresh_token'}
                or p.get('response_types',['code']) != ['code'] or not valid_scope(p.get('scope',SCOPE))):
            return error('invalid_client_metadata')
        uri = redirect_uris[0]
        requested = set(p.get('scope', SCOPE).split())
        # Google clients never get handset, Termux or push-test rights.
        # All callbacks are pinned exactly, with at most three client entries.
        if uri in GOOGLE_READ_REDIRECTS and not requested <= GEMINI_READ_SCOPES:
            return error('invalid_scope')
        cid = next((key for key, client in clients.items()
                    if client.get('redirect_uri') == uri), None)
        if cid is None:
            if len(clients) >= 3:
                return error('temporarily_unavailable')
            cid = secret('bob_')
        clients[cid] = {'redirect_uri':uri}
        return {'client_id':cid, 'client_id_issued_at':int(now), 'redirect_uris':[uri],
                'grant_types':['authorization_code','refresh_token'], 'response_types':['code'],
                'token_endpoint_auth_method':'none', 'scope':p.get('scope', SCOPE),
                'client_name': ('Bob Antigravity Read-only' if uri == ANTIGRAVITY_REDIRECT else
                                'Bob Gemini Read-only' if uri == GEMINI_REDIRECT else 'Bob Lesezugang')}
    if action == 'begin':
        cid = p.get('client_id','')
        if cid not in clients or p.get('redirect_uri') != clients[cid]['redirect_uri']:
            return error('invalid_client')
        requested = set(p.get('scope', SCOPE).split()) if isinstance(p.get('scope', SCOPE), str) else set()
        if (clients[cid]['redirect_uri'] in GOOGLE_READ_REDIRECTS
                and not requested <= GEMINI_READ_SCOPES):
            return error('invalid_scope')
        if (p.get('response_type') != 'code' or not valid_scope(p.get('scope', SCOPE))
                or p.get('resource') != RESOURCE or p.get('code_challenge_method') != 'S256'
                or not re.fullmatch('[A-Za-z0-9_-]{43}', p.get('code_challenge',''))
                or not 1 <= len(p.get('state','')) <= 1024):
            return error()
        if len(pending) >= 128:
            return error('temporarily_unavailable')
        nonce = secret()
        pending[digest(nonce)] = {k:p[k] for k in ('client_id','redirect_uri','state','code_challenge')}
        pending[digest(nonce)]['expires'] = now + 900
        pending[digest(nonce)]['scope'] = p.get('scope', SCOPE)
        # The resource was explicitly checked above. Bind the grant to it.
        pending[digest(nonce)]['resource'] = RESOURCE
        return {'request':nonce}
    if action in ('pending', 'approve', 'deny'):
        key = digest(p.get('request',''))
        req = pending.get(key)
        if not req:
            return error('invalid_request')
        if action == 'pending':
            client = clients.get(req.get('client_id'), {})
            return {'ok':True, 'scope':req.get('scope', SCOPE),
                    'client_name': ('Antigravity CLI' if client.get('redirect_uri') == ANTIGRAVITY_REDIRECT else
                                    'Gemini CLI' if client.get('redirect_uri') == GEMINI_REDIRECT else 'ChatGPT')}
        pending.pop(key)
        response = {'redirect_uri':req['redirect_uri'], 'state':req['state'], 'iss':ORIGIN}
        if action == 'deny':
            return {**response, 'error':'access_denied'}
        until = min(float(p.get('until',0)), now + GRANT_TTL)
        if until <= now or len(grants) >= 32:
            return {**response, 'error':'access_denied'}
        gid, code = secret(), secret('boc_')
        grants[gid] = {'client_id':req['client_id'], 'expires':until, 'created':now,
                       'scope':req.get('scope', SCOPE),
                       'resource':req.get('resource', RESOURCE)}
        codes[digest(code)] = {**req, 'grant':gid, 'used':False, 'expires':now+CODE_TTL}
        return {**response, 'code':code}
    if action == 'token':
        cid = p.get('client_id','')
        if cid not in clients:
            return error('invalid_client')
        # Keep strict audience binding, but distinguish a missing/mismatched
        # OAuth Resource Indicator from an unsupported scope. Never echo the
        # client-supplied resource, scope, client ID or token in these errors.
        # Antigravity CLI 1.5.3 omits the resource indicator for OAuth
        # token requests during MCP scope step-up. An omission may inherit the
        # resource explicitly bound to the approved grant (RFC 8707). Only
        # the pinned Antigravity redirect is eligible for this exception.
        missing_resource = 'resource' not in p
        antigravity = clients[cid].get('redirect_uri') == ANTIGRAVITY_REDIRECT
        if missing_resource and not antigravity:
            return {'error':'invalid_target', 'error_description':'resource_missing'}
        if not missing_resource and p['resource'] != RESOURCE:
            return {'error':'invalid_target', 'error_description':'resource_mismatch'}
        if not valid_scope(p.get('scope',SCOPE)):
            return {'error':'invalid_scope', 'error_description':'unsupported_scope'}
        if p.get('grant_type') == 'authorization_code':
            record = codes.get(digest(p.get('code','')))
            verifier = p.get('code_verifier','')
            if (not record or record['client_id'] != cid or p.get('redirect_uri') != record['redirect_uri']
                    or not re.fullmatch(r'[A-Za-z0-9._~-]{43,128}',verifier)
                    or not hmac.compare_digest(challenge(verifier),record['code_challenge'])):
                return error('invalid_grant')
            bound_grant = grants.get(record['grant'], {})
            # Older grants predate the persisted resource field, but they
            # were all issued after begin() checked the exact RESOURCE.
            if missing_resource and (record.get('resource', RESOURCE) != RESOURCE or
                                     bound_grant.get('resource', RESOURCE) != RESOURCE):
                return {'error':'invalid_target', 'error_description':'resource_mismatch'}
            if 'scope' in p and set(p['scope'].split()) != set(bound_grant.get('scope', SCOPE).split()):
                return error('invalid_scope')
            if record['used']:
                grants.pop(record['grant'],None)
                return error('invalid_grant')
            record['used'] = True
        elif p.get('grant_type') == 'refresh_token':
            record = refresh.get(digest(p.get('refresh_token','')))
            grant = grants.get(record['grant']) if record else None
            if not grant or grant['client_id'] != cid:
                return error('invalid_grant')
            if missing_resource and grant.get('resource', RESOURCE) != RESOURCE:
                return {'error':'invalid_target', 'error_description':'resource_mismatch'}
            if 'scope' in p and set(p['scope'].split()) != set(grant.get('scope', SCOPE).split()):
                return error('invalid_scope')
            if record['used']:
                grants.pop(record['grant'],None)
                return error('invalid_grant')
            record['used'] = True
        else:
            return error('unsupported_grant_type')
        if record['grant'] not in grants:
            return error('invalid_grant')
        return mint(record['grant'])
    if action == 'check':
        record = access.get(digest(p.get('token','')))
        grant = grants.get(record['grant']) if record else None
        return {'valid':bool(grant), 'scope':grant.get('scope', SCOPE) if grant else None, 'resource':RESOURCE if grant else None}
    if action == 'revoke':
        record = access.get(digest(p.get('token',''))) or refresh.get(digest(p.get('token','')))
        grant = grants.get(record['grant']) if record else None
        if grant and grant['client_id'] == p.get('client_id'):
            grants.pop(record['grant'],None)
        return {}
    if action == 'list':
        # Safe owner-only summary. Never include access/refresh tokens or PKCE
        # material. This is a grant inventory, not a connector-platform check.
        rows = []
        for gid, grant in grants.items():
            redirect = clients.get(grant.get('client_id'), {}).get('redirect_uri')
            label = ('Antigravity CLI' if redirect == ANTIGRAVITY_REDIRECT else
                     'Gemini CLI' if redirect == GEMINI_REDIRECT else
                     'ChatGPT' if redirect == REDIRECT else 'Unbekannt')
            rows.append({'id':gid, 'created':grant['created'],
                         'expires':grant['expires'], 'client':label,
                         'scopes':sorted(set(str(grant.get('scope', SCOPE)).split()))})
        return {'grants':rows}
    if action == 'revoke-antigravity':
        # Independent owner-controlled Antigravity revocation; existing Google
        # Gemini and ChatGPT grants remain untouched.
        for gid, grant in list(grants.items()):
            client = clients.get(grant.get('client_id'), {})
            if client.get('redirect_uri') == ANTIGRAVITY_REDIRECT:
                grants.pop(gid)
        return {'ok':True}
    if action == 'revoke-gemini':
        # Owner-only through the Bob browser route. Invalidates all Gemini
        # access/refresh tokens without touching any ChatGPT grants.
        for gid, grant in list(grants.items()):
            client = clients.get(grant.get('client_id'), {})
            if client.get('redirect_uri') == GEMINI_REDIRECT:
                grants.pop(gid)
        return {'ok':True}
    if action == 'revoke-all':
        for kind in ('grants','access','refresh','codes','pending'):
            state[kind] = {}
        return {'ok':True}
    raise ValueError('Unknown OAuth operation')


def handle(conn, action, payload):
    account = payload.get('account','')
    if not isinstance(account,str) or not re.fullmatch('[a-f0-9]{64}',account):
        raise ValueError('Invalid account')
    if action == 'check':
        # Keep authorization current on every request, but return only the
        # matching access token and grant, not the complete OAuth JSON state.
        # The database may still need to detoast the state internally.
        row = conn.execute("""SELECT token, state->'grants'->(token->>'grant')
            FROM (SELECT state, state->'access'->%s AS token
                  FROM bob_oauth WHERE account=%s) AS selected""",
            (digest(payload.get('token','')),account)).fetchone()
        now = time.time()
        record, grant = row if row else (None,None)
        valid = bool(record and grant and record['expires'] > now
                     and grant['expires'] > now)
        return {'valid':valid, 'scope':grant.get('scope', SCOPE) if valid else None,
                'resource':RESOURCE if valid else None}
    if action in ('pending','list'):
        row = conn.execute('SELECT state FROM bob_oauth WHERE account=%s',(account,)).fetchone()
        return transition(dict(row[0]) if row else {}, action, payload)
    conn.execute('INSERT INTO bob_oauth(account) VALUES(%s) ON CONFLICT DO NOTHING',(account,))
    row = conn.execute('SELECT state FROM bob_oauth WHERE account=%s FOR UPDATE',(account,)).fetchone()
    state = dict(row[0])
    result = transition(state, action, payload)
    conn.execute('UPDATE bob_oauth SET state=%s::jsonb WHERE account=%s',(json.dumps(state),account))
    return result
