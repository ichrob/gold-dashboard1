# Bob Simulations-Einstieg: Quarantäne, Diagnosen und Zeitgrenze

Datum: 23.11.2026. Änderungen sind ausschließlich Modell-/PAPER-Code
und ändern weder Echtgeldorder noch KO-/Produkt-/Spot-Originale.

## 1. Kein blockiertes Schattenkonto nach unbeweisbarer Kurslücke

Die beiden getrennten `independent_intraday_paper`-Konten wurden bislang
auf Lebenszeit gesperrt, sobald `position.unresolved=True` gesetzt war.
Ein nachträglicher Spotkurs kann keinen ausführbaren Stop/Exit zur alten
Zeit belegen. Der alte Code ließ die Position aber dauerhaft im einzigen
`position`-Slot stehen.

**Korrektur (nur vorwärts, ohne Nachverkauf):**
- Ursprüngliche Modellposition und alle ursprünglichen Quellenzeiten als
  `inconclusive-source-gap` in einem dauerhaften, auf 20 Positionen pro
  Konto begrenzten lokalen Ledger-Abschnitt aufbewahren.
- Niemals einen Verkauf, Exit, Gewinn, Verlust oder Broker-Fill fingieren.
  Bereits als `inconclusive` gezählte Altpositionen nur einmal migrieren.
- Den ursprünglich eingesetzten Betrag weiter als **unklare Bindung**
  abziehen, wenn ein unabhängiges neues Signal das nächste Modell eröffnet.
  Risikobudget 1%, maximale Exposure 35/50% und 3%-Tageslimit gelten
  weiterhin, neu auf das freie Restbudget.
- Mindestens drei Minuten neues Einstiegscooldown nach der Quarantäne;
  nie denselben Signalkerzenschluss wiederverwenden.
- Solange eine Position unbewertet ist: `markedEquityEur=None` bzw.
  `totalEquityUnknown=True`; der geschlossene Kontostand und sein
  bisheriger Modellgewinn sind ausdrücklich **nicht** der wahre Totalwert.
- Die private Aufbewahrung ist bewusst begrenzt. Nach 20 ungeklärten
  Fällen werden weitere Einträge nicht zugelassen, statt Originale zu
  löschen oder Kapital künstlich freizugeben.

Damit können weitere **neue** Chancen trotz alter unentscheidbarer
Modellpositionen untersucht werden; die alten Fälle bleiben unbewertet.

## 2. CRV-Hindernis korrekt einordnen

Der bestehende `paper_simulation.paper_entry_reason_code` unterscheidet
`crv-obstacle` bereits. Jetzt übernimmt auch der kompakte
`paper_profit_summary.entry_block_code` diesen eigenen Code, bevor
das generische `no-direction` greift. Datierte Quellprobleme behalten
höhere Priorität. Kein CRV-Schwellwert wurde gesenkt.

## 3. Keine neue virtuelle Position nach Ende der Ausstiegsüberwachung

Die gemeinsame Markt-Einstiegserlaubnis kann bis 22:00 Uhr reichen.
`new_case` begrenzt die virtuelle Positionsüberwachung dagegen auf
21:45 Europe/Zurich. Bisher hätte ein neues Paper-Modell nach 21:45 ein
`endsAt < startedAt` erzeugen können. Der Papier-Einstieg prüft deshalb
getrennt das Montag–Freitag-Zeitfenster **08:00–21:45**.
Direkte `new_case`-Aufrufe nach diesem Cutoff scheitern ebenfalls.

## 4. Nicht geänderte Bereiche / weitere Bedingungen

- Die 15 bestehenden EUR-Simulationskonten bleiben in ihren Historien,
  Richtungs-/EMA-/Signalzeit-, Stop-, KO- und Kostenregeln bestehen.
  Die neue Quarantäne betrifft ausschließlich `early800` und `flex1000`.
- Bereits vorhandene Kandidaten-Fallbacks, Spot-/1m-/5m-Forschungsmodelle,
  SHORT-Vorbereitung und KO-Nachweisprüfungen werden weiterverwendet,
  nicht neu kopiert.
- Ein ungültiger oder fehlender KO-, Handelsplatz-, Geld/Brief-, Datenzeit-
  oder Originalsignalnachweis ist weiterhin **kein** Einstieg.
- Bisherige Hauptsignal-NEUTRAL-Fälle sind eine explizite Markt-Wartebedingung.
  Wir setzen nicht automatisch LONG oder SHORT.
- Nur prospektive, gleichstartende Konten mit originalen gepaarten
  Kandidaten und abgeschlossenen Ausstiegen können später die beste
  Einstiegsstrategie belegen. Bestehende Studien werden nicht umbewertet.
- Keine automatisierten Echtgeldorders, kein Abo, keine neue externe Datenquelle,
  keine DB-Migration, keine zusätzlichen Hintergrundservices.
- Eine erfolgreiche PR-CI allein bestätigt keinen Render-Rollout.

Tests:
`python -m unittest -v test_independent_intraday_paper.py test_paper_profit_summary.py test_paper_entry_monitor_window.py`
und vollständige Bob-CI.
