"""Render only stored research, no client script or research execution."""
import html
import json
import math
from urllib.request import Request, build_opener

from bob_auth import NoRedirect

LABELS={"trend":"Trendfolge","breakout":"Ausbruch","fibonacci":"Fibonacci",
        "momentum":"Momentum","reversal":"Trendumkehr","range":"Seitwärts",
        "adaptive":"Marktphasenstrategie","random":"Zufall","no_trade":"Abwarten"}
STATES={"descriptive_only":"Historische Modellrechnung","insufficient_data":"Zu wenig Originaldaten",
        "awaiting_candidate":"Wartet auf Forschungskandidaten","collecting":"Sammelt unabhängige Sitzungen",
        "independent_review_candidate":"Unabhängige Prüfung empfohlen",
        "no_forward_advantage":"Kein Vorteil belegt","insufficient_forward_evidence":"Zu wenig neue Evidenz",
        "protocol_changed_review_required":"Protokoll geändert – Prüfung erforderlich"}
FINDINGS={"collect_walk_forward_evidence":"Weitere Walk-Forward-Daten sammeln",
          "collect_more_closed_cases":"Weitere abgeschlossene Fälle sammeln",
          "candidate_for_frozen_forward_review":"Kandidaten unabhängig nachprüfen",
          "no_robust_historical_advantage":"Kein robuster historischer Vorteil belegt",
          "collect_paired_opportunities":"Weitere vergleichbare Einstiege untersuchen",
          "review_filter_in_independent_forward_cohort":"Einstiegsfilter unabhängig vergleichen",
          "collect_original_minute_history":"Weitere Original-Minutenkerzen erforderlich"}


def esc(v):
    return html.escape(str(v),quote=True)


def pct(v):
    return ("%+.2f %%"%v).replace(".",",") if type(v) in (int,float) and math.isfinite(v) else "—"


LEGACY_ACTIONS={
    "archive_summary_candidate":"Abschluss sichern",
    "review_for_transition":"Übernahme prüfen",
    "position_evidence_required":"Positionsstatus prüfen",
    "retain_prospective_evidence":"Vergleichsdaten weiter sammeln",
    "keep_monitoring_open_virtual_position":"Offene Modellposition weiter überwachen"}


def euro(v):
    return ("%+.2f €"%v).replace(".",",") if type(v) in (int,float) and math.isfinite(v) else "—"


def risk_section(risk):
    if not isinstance(risk,dict):
        return ""
    out=["<h3>Risikobudget und Positionsgröße</h3>",
         "<p>Original beobachtete Spot-Modellfälle; keine tatsächlichen Produktgewinne und keine durchgehende Kontorendite.</p>"]
    def count(v):
        return esc(v) if type(v) is int and v>=0 else "—"
    names={"control3":"3 % Tagesgrenze","extended5":"5 % Tagesgrenze",
           "researchOnly":"Forschung ohne Tagesgrenze","half":"0,5 % Risiko",
           "threeQuarter":"0,75 % Risiko","control":"1 % Risiko"}
    rows=risk.get("arms") or []
    if rows:
        out.append("<table><thead><tr><th>Risikobudget</th><th>Abschlüsse</th><th>Ungeklärt</th><th>Netto*</th></tr></thead><tbody>")
        for row in rows[:3]:
            out.append("<tr><td>"+esc(names.get(row.get("arm"),"Unbekannt"))+
                       "</td><td>"+count(row.get("closed"))+"</td><td>"+count(row.get("unknown"))+
                       "</td><td>"+euro(row.get("knownNetAcrossIsolatedEpochsEur"))+"</td></tr>")
        out.append("</tbody></table>")
    else:
        out.append("<p>Risikobudget-Ergebnisse noch nicht verfügbar.</p>")
    sizing=risk.get("positionSizing") or {}
    if sizing.get("arms"):
        out.append("<p>Vergleichbare Abschlüsse: "+count(sizing.get("pairedClosed"))+
                   " · Ungeklärt: "+count(sizing.get("unknown"))+"</p>")
        out.append("<table><thead><tr><th>Risiko je Trade</th><th>Einsatz Ø</th><th>Kosten*</th><th>Netto*</th></tr></thead><tbody>")
        for row in sizing["arms"][:3]:
            out.append("<tr><td>"+esc(names.get(row.get("arm"),"Unbekannt"))+
                       "</td><td>"+euro(row.get("averageAllocationEur"))+
                       "</td><td>"+euro(row.get("costEur"))+
                       "</td><td>"+euro(row.get("netEur"))+"</td></tr>")
        out.append("</tbody></table>")
    daily=(risk.get("daily") or {}).get("current")
    if isinstance(daily,dict):
        out.append("<h4>Tagesauswertung seit erster Beobachtung · "+esc(daily.get("day","—"))+"</h4>")
        out.append("<table><thead><tr><th>Variante</th><th>Abschlüsse</th><th>Blockiert</th><th>Netto*</th></tr></thead><tbody>")
        for row in daily.get("arms",[])[:3]:
            out.append("<tr><td>"+esc(names.get(row.get("arm"),"Unbekannt"))+
                       "</td><td>"+count(row.get("closed"))+"</td><td>"+count(row.get("capBlocked"))+
                       "</td><td>"+euro(row.get("netEur"))+"</td></tr>")
        out.append("</tbody></table><p>Beobachtungslücken: "+count(daily.get("gapsOver90s"))+
                   " · Keine vollständige Tagesabdeckung zugesichert.</p>")
    cost=risk.get("costImprovement") or {}
    out.append("<h4>Kostenbereinigter Einstieg und Gewinnsicherung</h4>")
    closed=cost.get("closed")
    if type(closed) is int and closed>0:
        out.append("<p>Vergleichbare Abschlüsse: "+count(closed)+
                   " · Ungeklärt: "+count(cost.get("unknown"))+"</p>")
        out.append("<table><thead><tr><th>Vergleich auf identischen Kursverläufen</th><th>Netto*</th></tr></thead><tbody>")
        for key,label in (("baselineNetEur","Kontrolle"),("entryFilterNetEur","Kostenfilter"),
                          ("profitProtectionNetEur","Gewinnsicherung"),("combinedNetEur","Kombiniert")):
            out.append("<tr><td>"+esc(label)+"</td><td>"+euro(cost.get(key))+"</td></tr>")
        out.append("</tbody></table><p>Ein ausgelassener Einstieg ist kein Gewinn. Vergleich ohne Ersatztrades.</p>")
    elif cost.get("status") in ("awaiting-first-eligible-entry","collecting"):
        out.append("<p>Noch keine vergleichbaren Abschlüsse der Kostenoptimierung.</p>")
    else:
        out.append("<p>Kostenvergleich derzeit nicht verfügbar.</p>")
    previous=(risk.get("daily") or {}).get("previousObservedDayTotals")
    if isinstance(previous,dict) and (previous.get("observedDays") or 0)>0:
        out.append("<h4>Dauerhafte Zusammenfassung früherer Beobachtungstage</h4><p>Erfasste Tage: "+
                   count(previous.get("observedDays"))+" · Beobachtungslücken: "+
                   count(previous.get("gapsOver90s"))+"</p>")
        out.append("<table><thead><tr><th>Variante</th><th>Abschlüsse</th><th>Netto*</th></tr></thead><tbody>")
        for row in previous.get("arms",[])[:3]:
            out.append("<tr><td>"+esc(names.get(row.get("arm"),"Unbekannt"))+
                       "</td><td>"+count(row.get("closed"))+"</td><td>"+
                       euro(row.get("netEur"))+"</td></tr>")
        out.append("</tbody></table><p>Kompakte Summen, keine vollständige Historie oder Löschfreigabe.</p>")
    out.append("<p>* Modellwerte nach angenommenen Kosten; keine automatische Strategiefreigabe.</p>")
    return "".join(out)


def transition_preflight_text(item):
    preflight=item.get("transitionPreflight")
    if not isinstance(preflight,dict):
        return ""
    state=preflight.get("state")
    if state=="retain_unique_or_non_candidate":
        return "<br><small>Eigenständige Studie beibehalten</small>"
    labels={"original_archive_restore":"Originalarchiv und Wiederherstellung",
            "central_scope_equivalence":"Gleichwertigkeit der zentralen Forschung",
            "verified_transition_receipt":"Geprüfter Übergangsbeleg",
            "central_daily_report_live_acceptance":"Produktive Tagesbericht-Abnahme",
            "unsettled_case_reconciliation":"Offenen Fall abschließen",
            "open_case_evidence":"Nachweis offener Fälle",
            "control_time_evidence":"Kontolaufzeit",
            "capital_cost_evidence":"Kapital- und Kostennachweis"}
    missing=preflight.get("missing")
    if not isinstance(missing,list):
        return ""
    safe=[labels[k] for k in missing if isinstance(k,str) and k in labels]
    return "<br><small>Übergang offen: "+esc("; ".join(safe) or "Prüfung erforderlich")+"</small>"


def legacy_section(snapshot):
    current=snapshot.get("legacyReview") or {}
    saved=((snapshot.get("latestReport") or {}).get("report") or {}).get("legacyReview") or {}
    rows=current.get("rows")
    if not isinstance(rows,list):
        current=saved
        rows=current.get("rows")
    out=["<h2>Bestehende Simulationen – Übergang</h2>"]
    if not isinstance(rows,list):
        return "".join(out+["<p>Bestandsaufnahme nicht verfügbar.</p>"])
    out.append("<p>Stand: "+esc(current.get("observedAt","—"))+
               " · Modellwerte; vollständiger Originalnachweis ausstehend. Keine Stilllegung freigegeben.</p>")
    out.append("<table><thead><tr><th>Simulation / Empfehlung</th><th>Abgeschlossen*</th><th>Offen</th></tr></thead><tbody>")
    for item in rows[:100]:
        pos=item.get("openVirtualPosition")
        position="Ja" if pos is True else "Nein" if pos is False else "Unbekannt"
        out.append("<tr><td>"+esc(item.get("profile","—"))+
                   " ("+esc({"regular":"Regulär","independent":"Intraday"}.get(item.get("family"),"Unbekannt"))+
                   ")<br>"+esc(LEGACY_ACTIONS.get(item.get("recommendation"),"Prüfung erforderlich"))+
                   transition_preflight_text(item)+
                   "</td><td>"+euro(item.get("closedModelNetEur"))+"</td><td>"+esc(position)+"</td></tr>")
    out.append("</tbody></table><p>* Bekannte abgeschlossene Modellwerte. Intraday-Werte über getrennte Perioden, keine durchgehende Kontorendite. Unbekannte Ergebnisse bleiben ungeklärt.</p>")
    out.append(risk_section(current.get("riskStudy")))
    catalog=current.get("studyCatalog") or []
    if catalog:
        names={"ema_paired_forward":"EMA-Vergleich","risk_budget":"Risikobudget",
               "position_size":"Positionsgröße","confirmed_scenarios":"Bestätigte Szenarien",
               "reaction_and_timing":"Reaktionszeit und Einstieg","source_quality_and_push":"Datenqualität und Push"}
        out.append("<h3>Weitere Studien</h3><ul>")
        for item in catalog[:20]:
            status={"not_integrated":"Noch nicht angebunden","separate_operational_tests":"Separate technische Überwachung",
                    "collecting":"Sammelt Evidenz","unavailable":"Nicht verfügbar",
                    "descriptive-review-required":"Vergleichsauswertung erforderlich",
                    "awaiting-first-eligible-entry":"Wartet auf geeigneten Einstieg",
                    "awaiting-first-live-check":"Wartet auf erste Beobachtung"}.get(item.get("status"),"Status gesondert prüfen")
            out.append("<li>"+esc(names.get(item.get("id"),"Weitere Studie"))+" · "+esc(status)+"</li>")
        out.append("</ul>")
    return "".join(out)


def fetch(base,token):
    if not base or not token:
        raise ValueError("research unavailable")
    if not base.startswith(("http://","https://")):
        base="http://"+base
    req=Request(base.rstrip("/")+"/intraday-research/read",data=b"{}",
                headers={"Content-Type":"application/json","X-Bob-Push-Token":token},method="POST")
    with build_opener(NoRedirect()).open(req,timeout=8) as response:
        body=response.read(131073)
    if len(body)>131072:
        raise ValueError("oversized response")
    result=json.loads(body)
    if not isinstance(result,dict) or result.get("mode")!="RESEARCH_ONLY":
        raise ValueError("invalid research response")
    return result


def render(snapshot):
    parts=["<h1>Gold-Forschung</h1>",
           "<p>Nur Forschung. Keine Orders, keine automatische Änderung der Handelsregeln.</p>"]
    latest=snapshot.get("latestReport") or {}
    report=latest.get("report") or {}
    if not snapshot.get("enabled"):
        parts.append("<p>Forschung ist nicht aktiviert oder momentan nicht erreichbar.</p>")
    elif not report:
        parts.append("<p>Der erste gespeicherte Bericht steht noch aus.</p>")
    else:
        parts.append("<p>Berichtstag: "+esc(latest.get("day","—"))+
                     " · "+esc(STATES.get(report.get("status"),"Unbekannt"))+"</p>")
        parts.append("<p>Originalkerzen: "+esc((report.get("evidence") or {}).get("bars","—"))+
                     " · Keine belegte Produktrendite.</p>")
        parts.append("<p>Kursquelle: "+esc((report.get("evidence") or {}).get("source") or "Unbekannt")+" · Referenzkurs, kein bestätigter Spot- oder Produktkurs.</p>")
        parts.append("<h2>Strategievergleich – unbekannter historischer Abschnitt</h2>")
        parts.append("<table><thead><tr><th>Strategie</th><th>Netto*</th><th>Trades</th></tr></thead><tbody>")
        for key,label in LABELS.items():
            v=((report.get("strategies") or {}).get(key) or {}).get("holdout") or {}
            if v:
                parts.append("<tr><td>"+esc(label)+"</td><td>"+pct(v.get("netPct"))+
                             "</td><td>"+esc(v.get("trades","—"))+"</td></tr>")
        parts.append("</tbody></table><p>* Theoretisches Referenzkursmodell mit angenommenen Kosten.</p>")
        forward=report.get("forwardReview") or {}
        parts.append("<h2>Unabhängiger Lernkreislauf</h2><p>"+
                     esc(STATES.get(forward.get("status"),"Noch keine Prüfung"))+"</p>")
        if forward.get("candidate"):
            parts.append("<p>Kandidat: "+esc(LABELS.get(forward["candidate"],"Unbekannt"))+
                         " · Ungeklärte Sitzungen: "+esc(forward.get("unknownSessions",0))+"</p>")
            parts.append("<table><thead><tr><th>Vergleich</th><th>Sitzungen</th><th>Trades</th><th>Netto*</th></tr></thead><tbody>")
            for cost in ("8","24"):
                for name in ("candidate","baseline"):
                    a=(forward.get("arms") or {}).get(cost,{}).get(name,{})
                    if a:
                        label=("Kandidat" if name=="candidate" else "Trendfolge")+" / "+cost+" bp"
                        parts.append("<tr><td>"+esc(label)+"</td><td>"+esc(a.get("sessions","—"))+
                                     "</td><td>"+esc(a.get("trades","—"))+"</td><td>"+
                                     pct(a.get("additiveNetPct"))+"</td></tr>")
            parts.append("</tbody></table><p>* Additive Modellwerte, keine Kontorendite.</p>")
        parts.append("<h2>Verbesserungsvorschläge</h2><ul>")
        for finding in report.get("findings",[]):
            parts.append("<li>"+esc(FINDINGS.get(finding.get("code"),"Weitere Prüfung erforderlich"))+
                         (" · "+esc(finding["policy"]) if "policy" in finding else "")+"</li>")
        parts.append("</ul>")
        parts.append("<h2>Hebelmodell</h2><table><thead><tr><th>Hebel</th><th>Fälle</th><th>KO</th><th>Netto*</th></tr></thead><tbody>")
        for a in (report.get("leverageProxy") or {}).get("arms",[]):
            parts.append("<tr><td>"+esc(a.get("leverage"))+"</td><td>"+esc(a.get("trades"))+
                         "</td><td>"+esc(a.get("knockouts"))+"</td><td>"+esc(a.get("net"))+"</td></tr>")
        parts.append("</tbody></table><p>* Fiktives gleiches Verlustbudget, keine echten Produktgewinne.</p>")
    parts.append(legacy_section(snapshot))
    parts.append('<p><a href="/">Zurück zu Bob</a></p>')
    return ('<!doctype html><html lang="de"><meta charset="utf-8"><meta name="viewport" '
            'content="width=device-width,initial-scale=1"><title>Bob Gold-Forschung</title>'
            '<style>body{font:16px system-ui;background:#10151c;color:#e8edf3;margin:0;padding:18px;'
            'max-width:850px;margin-inline:auto}h1{font-size:1.6rem}h2{font-size:1.1rem;margin-top:28px}'
            'table{border-collapse:collapse;width:100%;font-size:.85rem}th,td{text-align:left;'
            'border-bottom:1px solid #465160;padding:9px 4px}p{line-height:1.5;color:#c3cedb}'
            'a{color:#9bdbff}li{margin:8px 0}</style><main>'+"".join(parts)+"</main></html>").encode("utf-8")


def send(handler,base,token):
    try:
        snapshot=fetch(base,token)
    except Exception:
        snapshot={"enabled":False}
    body=render(snapshot)
    handler.send_response(200)
    for k,v in (("Content-Type","text/html; charset=utf-8"),("Cache-Control","no-store"),
                ("X-Content-Type-Options","nosniff"),("X-Frame-Options","DENY"),
                ("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'"),
                ("Content-Length",str(len(body)))):
        handler.send_header(k,v)
    handler.end_headers()
    handler.wfile.write(body)
