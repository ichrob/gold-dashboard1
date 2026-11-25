# EMA-Validierung nach unvollständiger Alt-Historie (23. November 2026)

Die bisherigen drei EMA-Schattenkonten behalten ihre **Original-Einstiege,
Ausgänge, Modell-Salden, Episoden und unveränderten EMA-Schwellen**.
Eine zuvor eingeführte Zählregel markiert `opportunityHistoryComplete=false`
für historische Legacy-Abschnitte. Dadurch konnte
`emaDistanceComparison.descriptiveReviewReady` auf einem laufenden Konto
niemals wahr werden, selbst wenn künftig ausreichend echte Originale vorliegen.

Deshalb initialisiert die zusätzliche `emaForwardReview`-Zählung erst
auf dem **ersten tatsächlichen Paper-Worker-Tick nach Rollout** eine neue
Auswertungsphase. Kein Backfill, kein Kapitalreset, keine Änderung an
bestehenden Trades oder Echtorderverhalten. Eine bereits vor
diesem Tick offene Position zählt erst recht nicht rückwirkend.

Jeder neue, nachweisbar geschlossene Spot-Proxy-Fall zählt nur,
wenn originale Signal-ID, Quellen-Zeitpunkte und modellierte variable
plus fixe Kosten vorhanden und zeitlich plausibel sind.
Unvollständige Exits werden separat als ausgeschlossen gezählt.
Jede Beobachtungslücke, unklare Position, ungültige Laufzeit
oder Epochen-Neustart markiert die Phase als unterbrochen.

Eine **rein beschreibende fachliche Prüfung** erfolgt erst
bei mindestens 30 neuen qualifizierten Abschlüssen je
EMA-Konto bei gleicher Phasenstartzeit, konsistenten Zählern und
ohne solche Unterbrechung. Die `legacyOpportunityHistoryComplete`-
Anzeige bleibt bestehen und darf nie als vollständig ausgegeben werden.
Das Vorhandensein von 30 Modellfällen ist **keine** verifizierte
Produkt-Nettorendite und **keine** statistisch belegte oder
automatisch übernommene Siegerstrategie.

Weiterhin: Spot-only, angenommene 0,6 % + 2 EUR Roundtripkosten,
5x-Modellhebel, kein Emittenten-Geld/Brief/KO-Beleg,
kein kostenloser Datenanbieterwechsel, keine Echtorders.

WICHTIGE PRÄZISIERUNG: Ein **bereits vor dem neuen Validierungsstart**
aufgetretener Datenlücken-Neustart bleibt als Legacy-Caveat sichtbar,
blockiert aber nicht dauerhaft künftige eigenständig geprüfte
Original-Abschlüsse. Nur neue Unterbrechungen nach dem gemeinsamen
Start sperren den künftigen Vergleich. Der Bericht speichert separat
den jeweiligen Startsaldo und die Summe der **neuen** belegten
modellierten Nettoabschlüsse. Unterschiedliche Startsalden werden
offengelegt; keine kausale Siegerbehauptung oder Gleichsetzung mit
einem durchgehend finanzierten Depot.

Die zwischenzeitlich eingeführte Legacy-Historienprüfung (`_ema_opportunity_history_evidence`) bleibt unverändert erhalten. Sie kann eine intakte erste Epoche explizit anerkennen, ohne frühere Lücken oder fehlende Signal-IDs zu erfinden. Die neue Vorwärtsvalidierung ist eine zusätzliche, getrennte Evidenzebene.

Parallel existiert jetzt auch Bobs eigenständige streng gepaarte Vorwärtskohorte `emaPairedForwardCohort`: Nur gleichzeitig identische Originalsignal-/Ein-/Ausstiegsketten zählen dort als echte Paare. Die hier ergänzte Einzelarm-Zählung berücksichtigt dagegen die belegten, aber möglicherweise **nicht gepaarten** Modellabschlüsse je Strategie. Beide voneinander getrennten Diagnosen bleiben optional und dürfen niemals Handelsentscheidungen oder Paper-Ausführungen blockieren.

Die parallel hinzugefügte `gapObservation`-Diagnose bleibt erhalten: Arbeits- und originale Spotquellen-Zeitlücken werden gesondert protokolliert, niemals durch einen rückwirkenden Stop-Fill ersetzt. Eine solche Lücke nach Vorwärts-Validierungsbeginn unterbricht auch den neuen Nachweiszeitraum.
