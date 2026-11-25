# Bob – transparente Einstiegshindernisse für Original-Spot-Schattenkonten

Stand: 23. November 2026. Forschungs-/Paper-Funktion, **keine Handelsfreigabe**.

## Problem und vorhandene Evidenz

Die regulären November-Paperkonten stehen wiederholt bei `no-direction`,
während die separaten frühen Studien (`early800`, `flex1000` und
drei EMA-A/B/C-Kontrollen) neue Originalkerzenmodelle nutzen.
`lastWait` enthält bislang jeweils nur den **letzten** Grund; dieselben
Gründe können hundertmal hintereinander auftreten. Ein einzelner
Screenshot oder eine letzte Fehlermeldung zeigt nicht, ob primär
Quellenfrische, 15m-Alignment, EMA, Signalalter, Spot-Abstand,
Risiko oder eine offene Modellposition den Einstieg verhinderte.
Die vorhandenen 15 Standardkonten haben separate Sperrzähler.

## Neue reine Diagnoseschicht

`independent_intraday_paper` führt für alle fünf isolierten Schattenarme
ein nur vorwärts gezähltes `gateAudit` ab der nächsten überprüften
Modellbewertung ein. Bei jedem echten neuen Auswertungstakt wird einmal
ein **fester, datenfreier Code** in eine von elf Kategorien gezählt:

- `source-or-candle`: Originalkurs / 1m, 5m oder ATR nicht genügend belegt
- `signal-not-found`: kein neuer Breakout oder keine 1m-/5m-Fortsetzung
- `trend-confirmation`: 15m-Ausrichtung oder entgegengesetztes bestätigtes Signal
- `ema-distance`: 0,5 %- oder 1,5/2,5-ATR-Abstand zu groß
- `signal-timing`: abgelaufene oder wiederverwendete Signalkerze, Cooldown
- `risk-budget`: Stop-Risikobudget / Tagesverlustgrenze
- `spot-chase`: aktueller Spot zu weit vom geschlossenen Signal entfernt
- `model-position`: virtuelle Position in Überwachung / virtueller Abschluss
- `session`: Handelsfenster geschlossen
- `source-gap`: unentscheidbare Originalkurslücke / neue isolierte Epoche
- `other-or-unclassified`: nicht katalogisierter, **nicht weitergeleiteter** Grund

Gesonderte Zähler halten echte **neue** Modell-Einstiegsereignisse,
Ausstiegsereignisse, unentscheidbare Ergebnisevents und unabhängige
Epoche-Neustarts fest. Diese Werte sind nicht mit den Prüfungszahlen
gleichzusetzen. Der vollständige Fall wird weiterhin ausschließlich in
der vorhandenen internen Modellspeicherung gehalten.

`bob_diagnostics(focus=simulation)` kann den bereits in der Pipeline
vorhandenen `independentIntradayPaper.accounts[].entryGateAudit` ausgeben,
ohne neuen Datenbankzugriff. Bei ungültigen/überzähligen Zählerwerten
erscheint `not-yet-observed` statt einer irreführenden Statistik.

## Schutz- und Kostenrahmen

- Nur zusätzliche feste Codes und ganzzahlige Tageszähler; kein neuer
  API-Abruf, kein zusätzlicher Hintergrundjob, kein Cloud-Upgrade.
- Kein Eingriff in Goldanalysen, Trend-/EMA-/Signalentscheidungen,
  Stopp/Ziel, KO-Nachweise, Produktfreigaben oder Orderprozesse.
- Tageszähler gelten für den aktuellen Schweizer Kalendertag.
  Historische Zeitpunkte werden nicht rekonstruiert.
- Bei einer isolierten Modell-Neuepoche bleibt der Tageszähler erhalten;
  der unbekannte alte Ausstieg wird nicht nachbewertet.
- **Prüfungen sind nicht Trade-Gelegenheiten**: beispielsweise
  60 `no-direction`-Prüfungen in 10 Minuten sind nicht 60
  unabhängige Handelschancen. `opportunities` wird weiterhin
  separat aus echten Signalen im bestehenden Modell geführt.
- `entryGateAudit` ist reine Diagnose, keine brokerbestätigte Rendite.

Tests: `python -m unittest -v test_paper_intraday_entry_gate_audit.py test_independent_intraday_paper.py` und vollständige Bob-CI.
