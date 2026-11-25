# Bob – DEGIRO-Handelsplatz- und Ausführungsforschung (21.11.2026)

**Geltung:** Rein lesende Prüfschicht für Gold-Turbos/KO-Produkte.
**Keine neue Kursquelle.** Bestehende Spot/CFD-/Emittentenpriorisierung,
Produktidentität, Geld-/Brief-Uhrzeiten und Freigaberegeln bleiben unverändert.
**Keine DEGIRO-API, PIN, automatische Order, Brokerfreigabe oder Kosten.**

## Bereits vorhanden – nicht doppeln
- Quellenvorrang Frankfurt/Tradegate/SG/BNP und Originalzeitprüfung.
- Screenshot-Zehnerliste, ISIN-, Faktor- und Venue-/Swiss-DOTS-Prüfung.
- SG-Bid-Only-Beobachtungen und echte zweiseitige Kurse statt Chartwerte.
- Portfolio-/Transaktions-CSV, Gebühren, E-Mail-Abgleich und Teil-Fills.
- Stop-/Ziel- und ATR-Studien der laufenden Paper-Konten.

## Sechs ergänzte Prüfungen

1. **Gleiche ISIN, mehrere Handelsplätze.** listing_venues(products, isin, generation)
   unterscheidet gleiche Instrumente von verschiedenen Listings. Ein bevorzugter
   Handelsplatz setzt einen expliziten, listenversionsgebundenen Originalbeleg
   voraus. Keine neue Kursquelle, keine Orderfreigabe.
2. **Stop-Auslösung versus Ausführung.** stop_execution_scenario
   beurteilt nur die ausdrücklich bekannte Triggerart LAST/BID/ASK, frische
   Produktkursbelege, Marktstatus und Market-Maker-Sichtbarkeit.
   STOP_LIMIT mit nicht marktgängigem Limit bleibt unentschieden.
   Ein beobachteter Geldkurs ist ausdrücklich kein bestätigter Fill.
   Laufende Paper-Ledger werden nicht nachträglich verändert.
3. **Orderraster und Stückzahl.** order_rule_review
   prüft ausdrücklich beobachtete Tick-/Lotgrössen, Preiseinschränkungen und
   Finanzrahmen. Keine pauschalen Tickannahmen für alle DEGIRO-Turbos.
   Bei belegtem Widerspruch blockiert buy_handoff den manuellen Entwurf.
4. **Orderlebenszyklus.** order_lifecycle
   trennt offen, teilweise gefüllt, bestätigt gefüllt, abgelaufen, storniert,
   abgelehnt. Exakte Fill-IDs werden idempotent gezählt, Konflikte gesperrt.
   Nur echte Broker-Ausführungsbelege bestätigen einen Fill.
5. **KO-Restwert.** knockout_settlement
   verlangt belegten Emittenten-Endstatus und einen passenden Kontoauszug
   für die Abrechnung. Fünf Werktage sind ohne Feiertagskalender nur eine
   unverbindliche Vergleichsmarke, keine Fälligkeitszusage.
6. **Produktgruppenberechtigung.** account_product_permissions
   ordnet nur ausdrücklich überprüfte Kontostati derselben Produktgruppe ein.
   Nach spätestens 24 Stunden ist dieser Status veraltet. Auch ein positiver
   Kontostatus erteilt keine ISIN- oder Handelsfreigabe.

## Einbindung
- degiro_product_audit.build legt neue Ergebnisse unter
  items[].executionResearch als Zusatzdiagnose ab.
- degiro_product_audit_panel.py zeigt Listings, Status der Kontoprüfung und
  gegebenenfalls KO-Restwertstatus im privaten, einklappbaren Produktbereich.
- degiro_manual_trade_handoff.buy_handoff berücksichtigt optional
  beobachtete brokerOrderRules für die reine manuelle Vorbereitung.
- Stopp-/Orderereignis-Interpreter sind derzeit eigenständige
  Offline-Recherchebausteine; für die Anbindung an neue prospective
  Studien sind separate Originalbelege und Abnahmetests nötig.

## Test
python -m unittest -v test_degiro_execution_research test_degiro_manual_trade_handoff test_degiro_product_audit

Anschliessend sind vollständige PR-/Main-CI, Render- und Samsung-Nachweis
erforderlich. GitHub-Merge oder Testcode allein beweist keine installierte App.

## Offizielle DEGIRO-Informationen
- https://www.degiro.ch/helpdesk/de/orders/ordertypen/was-ist-der-unterschied-zwischen-einer-stop-loss-order-und-einer-stop-limit-order
- https://www.degiro.ch/helpdesk/en/orders/order-issues/why-has-my-order-has-been-rejected
- https://www.degiro.ch/helpdesk/en/orders/order-issues/why-has-my-order-been-filled-multiple-parts
- https://www.degiro.ch/helpdesk/en/trading-possibilities/when-will-terminated-structured-product-be-removed-my-account
- https://www.degiro.ch/data/pdf/ch/Orders_und_Orderausfuehrungsgrundsaetze.pdf
