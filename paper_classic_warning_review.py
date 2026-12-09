"""Bounded, I/O-free adapter of the original six-arm early-warning review.

Only active cases and the presence of this observation's archived warning ID
cross the private boundary. No historical payload, quote fetch or durable write.
"""
import json
import os
import sqlite3

import early_warning_external_review as review
import early_warning_spot_study as original


def plan_review(state, bundle, market, selections, quotes, now, quote_expiry):
    if any(k in os.environ for k in ('RENDER', 'RENDER_SERVICE_ID', 'RENDER_EXTERNAL_URL')):
        raise ValueError('external research only')
    if (state.get('version') != review.VERSION or type(state.get('count')) is not int
            or not 0 <= state['count'] <= review.MAX_CASES
            or not isinstance(state.get('cases'), list)
            or len(state['cases']) > min(state['count'], review.MAX_ACTIVE)
            or len(json.dumps(state, allow_nan=False).encode()) > 262144):
        raise ValueError('invalid bounded review state')
    before = {}
    for case in state['cases']:
        key = case['id']
        if (key in before or case.get('version') != review.VERSION or case.get('status') != 'open'
                or key != f"{review.VERSION}:{int(case['barAt'])}:{case['direction']}"):
            raise ValueError('invalid active review identity')
        before[key] = case
    # This is the same adapter-only normal-confirmation clock as the retired
    # local writer. Accelerated confirmation retains its own original clock.
    market = dict(market)
    if (market.get('confirmationAt') is None and market.get('entryTiming') == 'five-minute-confirmation'
            and type(market.get('analysisBarAt')) is int):
        market['confirmationAt'] = market['analysisBarAt'] + 300000
    quality = original.original(bundle, market, now)
    if (bundle.get('spots') or {}).get('estimated') is not False:
        quality['verified'] = False
    chosen = {'warning': selections['early1000dec'], 'confirmed': selections['normal1000dec']}
    deadlines = []

    def used(product):
        if product.get('status') == 'observing':
            deadline = quote_expiry(quotes, product['isin'], now)
            if deadline is not None:
                deadlines.append(deadline)

    def entry(*args):
        product = review.product_entry(*args)
        used(product)
        return product

    def observe(product, *args):
        value = review.product_observe(product, *args)
        used(product)
        return value

    def advance(*args):
        return review.advance(*args, entry_fn=entry, observe_fn=observe)

    occupied = state.get('occupied')
    warning = market.get('earlyWarning') or {}
    bar = warning.get('signalBarAt')
    candidate = (f"{review.VERSION}:{bar}:{warning['direction']}"
                 if type(bar) is int and warning.get('direction') in ('LONG', 'SHORT') else None)
    if occupied is not None and (occupied != candidate or occupied in before):
        raise ValueError('invalid archived review identity')
    db = sqlite3.connect(':memory:')
    try:
        db.execute('CREATE TABLE review(id TEXT PRIMARY KEY, active INTEGER NOT NULL, payload TEXT NOT NULL)')
        for key, case in before.items():
            db.execute('INSERT INTO review VALUES(?,1,?)', (key, json.dumps(case, allow_nan=False)))
        if occupied is not None:
            # Presence only; the closed historical payload never crosses here.
            db.execute("INSERT INTO review VALUES(?,0,'{}')", (occupied,))
        result = review._tick(db, original.warning_eligible, quality, market, chosen, quotes, now,
                              advance_fn=advance, total_count=state['count'])
        changes = []
        for key, raw in db.execute("SELECT id,payload FROM review WHERE payload!='{}' ORDER BY id"):
            after = json.loads(raw)
            if before.get(key) != after:
                changes.append(after)
        return dict(version=review.VERSION, state='committed', outcome=result['status'],
                    previousSlot=state['previousSlot'], count=state['count']+int(result['newCase']),
                    active=result['active'], newCase=result['newCase'], cases=changes,
                    quoteExpiresAt=min(deadlines) if deadlines else None)
    finally:
        db.close()
