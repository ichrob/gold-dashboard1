# Prospektive gepaarte EMA-Auswertung – Bob, 23.11.2026

## Anlass

Die drei gleich begonnenen 1.000-EUR-EMA-Schattenkonten vergleichen
`0,5 %`, `1,5 ATR` und ein dynamisches `1,5–2,5 ATR`.
Die bestehende read-only Ansicht `emaPairedComparison` prüft nur
die **letzten acht** gespeicherten Modellabschlüsse je Konto.
Zum Untersuchungsbeginn hatte noch kein EMA-Abschluss eine
vollständige Original-Signal-ID. Solche alten Fälle werden nicht
rückwirkend als gepaart oder gewinnbringend ausgegeben.

Eine sinnvolle Vorwärts-Auswertung braucht **mehr als acht**
streng gemeinsame Fälle, ohne komplette alte Marktarchive in
die laufende Datenbank zu laden.

## Neue bounded, persistent und datensparsam

`paper_ema_paired_cohort` wird im selben bestehenden Paper-Tick
ausschließlich als **Beobachtung** aufgerufen.
Der neue gespeicherte Kontrollabschnitt `emaPairedForward`
startet erst beim ersten Tick nach Freigabe; der erste Tick
ist Initialisierung, **kein** nachträglicher Abschluss.

Nur ein neu registrierter `exits`-Zuwachs pro Konto und Tick
mit vollständig vorhandenen modellierten Originaldaten darf
als Abschlusshinweis zählen. Bedingungen:

- Exakt dieselbe Signal-ID und der Originalquellzeitpunkt
  des Entry-Signals, gleiche Richtung und Signalklasse.
- Identische Modell-Entry-Zeit und -Original-Spot-Quellzeit.
- Identische Abschlusszeit und originaler Abschlusskurs-Zeitstempel.
- Nur beobachtete Exit-Gründe, keine Kurslücken, kein
  Rücksetzen in eine unabhängige Epoche, kein Broker-Fill.
- Gebuchte Modell-Nettozahlen **nach den vorab modellierten
  Kostenannahmen**, nicht nach tatsächlichen DEGIRO-Gebühren.

Wenn eine Variante nicht einsteigt oder anders aussteigt,
ist die Gelegenheit ausdrücklich **nicht gepaart**.
Die Nettozahl des Nicht-Einstiegs wird NICHT mit Null
aufgefüllt. Ungültige Originale sind getrennt gezählt.
Der laufende Speicher hält maximal 64 unvollständige
Paar-Kandidaten und 12 jüngste vollständig gepaarte Fälle;
ältere gepaarte Ergebnisse bleiben nur als Zähler und
Netto-Summe erhalten. Dadurch kann auch nach dem neunten
Fall ein aggregierter Vergleich anwachsen.

`independentIntradayPaper.emaPairedForwardCohort` liefert
die gefilterten aggregierten Zahlen ohne Rohkurse,
ISINs, URLs, personenbezogene Daten oder ursprüngliche
Signal-IDs. Bei mindestens **30 belegten neuen gepaarten
Abschlüssen** erscheint lediglich `review-required`,
niemals `strategyWinnerConfirmed=true`.

## Grenzen

Ein gepaarter Vergleich **nur der gemeinsamen Einstiege**
kann eine strengere EMA-Variante bevorzugen, weil ihre
abgelehnten Chancen nicht im Netto-Nenner stehen.
Deshalb ist diese Analyse ausdrücklich *nicht* der
alleinige Beweis für eine bessere Einstiegsregel.
Die bereits vorhandenen `entryGateAudit`-Werte und die
`emaDistanceComparison`-Zähler bleiben daneben notwendig.
Gemeinsame modellierte Stop-/Exit-Regeln allein beweisen
keinen real ausführbaren KO-Handel.

Es gibt **keine** neue Datenquelle, automatische Order,
neue Cloud-/Render-Ressource, Änderung an bestehenden
Kontoständen, Risikobudget, Stop/Ziel, Gold-Richtung,
Produktfreigabe oder Ausstiegszeit.
Die Tests sind rein offline; Prod-/Render-Rollout muss
nach Merge unabhängig bestätigt werden.
