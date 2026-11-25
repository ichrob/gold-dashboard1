# Vergleich EMA 3.000 EUR vs. Frühwarn 1.000 EUR — 23.11.2026

## Abgelesene, nicht verifizierte Modellkonten

Read-only Bob-Diagnose, 23. November 2026, ca. 18:00 UTC:
- `ema3000nov`: 3.000,00 EUR Start, 3.286,25623 EUR im Modell,
  +286,25623 EUR (+9,5419 %), angenommene Kostenbelastung 20,70377 EUR.
- `early1000dec`: 1.000,00 EUR Start, 925,52277 EUR im Modell,
  -74,47723 EUR (-7,4477 %), angenommene Kostenbelastung 7,77723 EUR.
- Deskriptive Differenz der Kontorenditen: ca. 16,9896 Prozentpunkte.
  **Kein gepaarter Strategieeffekt**: andere Kapitalbeträge,
  andere Startzeitpunkte, nicht dieselben Entry-/Exit-Gelegenheiten.
- Rein rechnerische Kontozerlegung aus Modellgewinn plus bereits gebuchten
  *Annahme*-Kosten: EMA +306,96 EUR und Frühwarn -66,70 EUR.
  Dies sind **keine** Originalprodukt-Bruttorenditen.
- EMA-Forward-Holdout: zwei Validierungsfälle mit -14,1475 EUR insgesamt,
  und Frühwarn nur ein Validierungsfall mit +12,2416 EUR.
  Bereits diese Kleinstichprobe widerspricht einem sicher bestätigten
  EMA-Vorteil.
- Modell-Exit-Nachbetrachtung erfasst EMA nur 5 Reflexionen
  (3 modellbewertbar, 2 unbekannt) und Frühwarn nur 3
  (1 bewertbar, 2 unbekannt). Ihre Zwischensummen dürfen nicht mit
  gesamten Kontorenditen gleichgesetzt werden.
- Die Gesamtverluste der Frühwarnung lassen sich **nicht** eindeutig
  anhand der *aktuell* eingestellten Einstiegssperren rückwirkend erklären.
  Die Snapshot-Werte belegen keine ursprünglichen Produkt-Geld/Brief-Kurse,
  DEGIRO-Ausführung und keine vollständigen Exit-Gründe.

## Codepfad und Unterschiede

Die Profile in `paper_portfolios.POLICIES` sind getrennt:
- EMA verwendet `relaxed_ema=True`, einen eigenen experimental
  EMA-2,5-ATR-Plan und maximal 300 Minuten Haltedauer.
- Frühwarn ist eine getrennte frische Dezember-Kampagne aus
  `early1000oct`, mit `early_warning=True`; ein Einstieg setzt den
  gültigen `early-warning-paper-v2`-Plan voraus.
- Beide haben experimentelle virtuelle, nicht ausführungsbestätigte
  Kosten und werden nicht durch diese Analyse umkonfiguriert.
- In der 23.11.-Momentaufnahme waren für EMA 3.522 der insgesamt 3.616
  protokollierten Prüfungen neutral/ohne bestätigten Goldplan; bei
  Frühwarn 2.412 ohne gültige aktuelle Frühwarnung und weitere
  1.015 Hindernisse im CRV-Kontext (teils innerhalb langer Freitexte).
  Das erklärt **Nicht-Einstiege**, nicht automatisch die alten Verluste.

## Neue lesende Diagnose

`paper_strategy_contrast.compare` nimmt ausschließlich die ohnehin
redigierten Werte von `paper_profit_summary.snapshot`, ohne SQL-Zugriff
oder zusätzliche Marktdatenabrufe. In `paperProfitEvidence.strategyContrast`
werden die beiden Konten auf numerische Konsistenz geprüft und ausschließlich
deskriptiv gegenübergestellt. Es gibt klare Codes für
`different-start-times`, `different-initial-capital`,
`insufficient-forward-validation-cases`,
`unpaired-entries-and-exits`, `unpriced-exit-reflections` sowie
fehlenden Originalprodukt-Nachweis. Bei unvollständigen oder widersprüchlichen
Kontrollen wird der Vergleich verweigert.

Die Funktion ist rein lesend, umfasst keine neueröffnete Simulation,
keine neue Produktbewertung, keine Stopp-/Ziel-/Einstiegsänderung,
keine Echtgeldorder und keinen selbsttätigen Gewinnerwechsel.

## Nächster valider Vergleich

Ein kausaler Test benötigt **zwei neue gleich hohe Modellkonten mit
demselben tatsächlichen Beginn** und dieselbe frische Reihe von originalen
beobachteten Markt-/Produkteingaben. Ein und dieselbe Opportunity muss
parallel beiden vorab fixierten Regeln vorgelegt werden. Vollständige
Zeitstempel, Entry-/Exit- und Kostenpfade, Verhinderungsgründe,
Nichteinstiege sowie fehlende Beobachtungen gehören in beide Arme.
Kein rückdatiertes Auffüllen. Erst nach genügend unabhängigen,
zeitlich gepaarten und auswertbaren Fällen ist eine neue Hypothese zu
Stop-, Zeit- oder Frühwarn-Bestätigungsregeln sinnvoll. Die derzeitigen
laufenden Konten und ihre Originaldaten bleiben unverändert.
