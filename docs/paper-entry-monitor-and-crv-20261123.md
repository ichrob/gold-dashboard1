# Bob: Paper-Einstiege nach Evidenz statt nach pauschaler Sperrfreigabe

Stand: 23. November 2026. Kein Echtgeldhandel, keine Abonnements.

## Gemeinsam mit bereits umgesetzten Reparaturen

- PR #1988 hat die dauerhaft blockierten `early800`- und
  `flex1000`-Schattenkonten durch neue **isolierte**
  Paper-Epochen nach unentscheidbaren Quelllücken repariert.
  Der ursprüngliche mögliche Modellgewinn/-verlust bleibt
  **unbekannt**. Neue fiktive Anfangskapitalbeträge gehören
  nur der neuen Epoche; sie dürfen niemals mit früherem
  Gewinn zu einer Gesamtperformance addiert werden.
  Begrenzung: höchstens drei solche Neustarts je Schweizer
  Tag und nur neue originale Signalzeitpunkte.
- Bereits in `main`: unabhängige 1m-/5m-Spot-Folgeimpulse,
  800-/1.000-€-November-Vergleiche, Papier-Stop/Ziel-Fallback,
  Ranglisten-Suche nach weiteren Kandidaten, gebundene KO-Risiken.
  Diese werden **nicht** zusätzlich dupliziert.

## Neue konkrete Verbesserungen dieses PR

1. `paper_profit_summary.entry_block_code` weist einen erkennbaren
   Frühwarn-CRV-Gegner ("Mindest-CRV bis zur Hürde nicht erfüllt")
   als `crv-obstacle` aus. Andernfalls konnte der generische
   Satzteil "abwarten" den Status `no-direction` auslösen.
   Die Quellenfrische hat weiterhin Vorrang; die CRV-Regel
   ist nach wie vor eine echte Voraussetzung für einen Einstieg.

2. `paper_simulation.paper_entry_window` verhindert neue
   **virtuelle** Positionen ab 21:45 Uhr Zürich.
   Der bisherige Markt-/Broker-Einstiegsrahmen bis 22:00
   war größer als die virtuelle Exit-Überwachung bis 21:45.
   Dadurch konnten sonst Modellpositionen mit
   `endsAt <= startedAt` erzeugt werden.
   Die Regel gilt nur für neue Paper-Positionen; bereits
   bestehende müssen weiterhin bis zur tatsächlich
   beobachtbaren Schließung überwacht werden.
   Die ursprünglichen Signal-, KO-, Kosten- und Produkt-
   Freigabebedingungen bleiben unberührt.

3. Neue Offline-Regressionen prüfen CRV-Gate-Priorität,
   Schweizer Tages-/Wochenendgrenzen und
   direkten ungültigen `new_case`-Aufruf.

## Bewusst nicht freigegeben

- Gold-NEUTRAL wird nicht eigenmächtig zu LONG/SHORT.
- Ein Ranking-Eintrag ist noch kein bestätigter Broker-Geld/Brief
  oder ausführbarer Handelsplatz.
- Fehlende Original-Emittentenquoten, heutige KO-Bedingungen,
  falsche Basiswerte und Swiss-DOTS-Only-Nachweise werden nicht
  durch frei erfundene Zahlen ersetzt.
- Ein virtueller positiver Kontostand beweist noch keine
  brokerbestätigte Netto-Rendite. Unbeobachtete Datenlücken
  bleiben unbewertet.
- Ein neues Modul auf GitHub ist nicht automatisch
  auf Render verifiziert. Main-CI und zwei Render-Deploys
  müssen separat erfolgreich sein.
