"""Small durable outbox for automatic trade closure notices; no broker actions."""
import hashlib
import json
import time


def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS bob_trade_completion_notice (
        trade_id TEXT NOT NULL REFERENCES bob_real_trades(id),
        subscription_id BIGINT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        status TEXT NOT NULL DEFAULT 'pending',
        attempted_at TIMESTAMPTZ,
        PRIMARY KEY(trade_id,subscription_id))""")


def enqueue(conn, trade_id):
    """Called in the same transaction as an automatic closure, before detach."""
    conn.execute("""INSERT INTO bob_trade_completion_notice(trade_id,subscription_id)
        SELECT %s,id FROM subscriptions
        WHERE (trade_enabled=TRUE AND active_trade=TRUE
          AND (background_config->'trade'->>'tradeId'=%s OR
               background_config->>'journalTradeId'=%s OR trade_monitor->>'tradeId'=%s)
          AND (background_config->'trade'->>'tradeId' IS NULL OR background_config->'trade'->>'tradeId'=%s)
          AND (background_config->>'journalTradeId' IS NULL OR background_config->>'journalTradeId'=%s)
          AND (trade_monitor->>'tradeId' IS NULL OR trade_monitor->>'tradeId'=%s))
          OR (trade_enabled=TRUE AND jsonb_typeof(background_state->'portfolioSeen')='array'
              AND background_state->'portfolioSeen' ? %s)
        ON CONFLICT DO NOTHING""",(trade_id,)*8)


def message(trade_id, now=None):
    now=int(time.time()) if now is None else now
    tag='bob-trade-closed-'+hashlib.sha256(trade_id.encode()).hexdigest()[:32]
    return {'title':'Bob · Trade geschlossen',
            'body':'Bob hat die Überwachung automatisch beendet. Abrechnung und Ergebnis werden nur anhand vorhandener Nachweise angezeigt.',
            'tag':tag,'renotify':False,'data':{'kind':'trade-closure',
                'eventKind':'trade-closed','tradeId':trade_id,'url':'/#trade',
                'expiresAt':(now+180)*1000}}


def deliver(db, send):
    """Claim once before network I/O. No retry after an ambiguous provider result.

    Browser/provider acceptance is not handset display. A crash after claim is
    visibly unconfirmed; it must not trigger a duplicate real notification.
    """
    with db() as conn:
        rows=conn.execute("""WITH selected AS (
          SELECT n.trade_id,n.subscription_id FROM bob_trade_completion_notice n
          JOIN subscriptions s ON s.id=n.subscription_id AND s.trade_enabled=TRUE
          WHERE n.status='pending' AND n.created_at>now()-interval '15 minutes'
          ORDER BY n.created_at LIMIT 5 FOR UPDATE OF n SKIP LOCKED
        ), claimed AS (
          UPDATE bob_trade_completion_notice n SET status='attempt-unconfirmed',attempted_at=now()
          FROM selected p WHERE n.trade_id=p.trade_id AND n.subscription_id=p.subscription_id
          RETURNING n.trade_id,n.subscription_id
        ) SELECT c.trade_id,c.subscription_id,s.subscription FROM claimed c
          JOIN subscriptions s ON s.id=c.subscription_id AND s.trade_enabled=TRUE""").fetchall()
        conn.commit()
    count=0
    for tid,sid,subscription in rows:
        try:
            accepted=send(subscription,message(tid),180) is True
        except Exception:
            accepted=False
        if accepted:
            with db() as conn:
                conn.execute("""UPDATE bob_trade_completion_notice SET status='provider-accepted'
                  WHERE trade_id=%s AND subscription_id=%s AND status='attempt-unconfirmed'""",(tid,sid))
                conn.commit()
            count+=1
    return count

