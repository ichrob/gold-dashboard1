# Transparenter EMA-Dreiervergleich – Auswertungsnachweis

Zusatz zu `docs/ema-distance-forward-trials-20261123.md`.
Nur ein **read-only Diagnosedokument**, keine geaenderte Einstiegs-, Exit-,
Kosten-, KO- oder Order-Logik. Die drei ab 23.11. neu gestarteten und
gleichzeitig initialisierten Schattenkonten `ema_fixedpct1000`,
`ema_fixedatr1000` und `ema_adaptiveatr1000` bleiben unveraendert.

`independentIntradayPaper.emaDistanceComparison` meldet jetzt:

* Gleicher urspruenglicher Startzeitpunkt und Startkapital (1.000 EUR).
* Ob alle drei **gerade offenen** Original-Spot-Modellpositionen tatsaechlich
  denselben Zeitpunkt, die gleiche Richtung, Kurs, Einsatz, Stop und Ziel
  enthalten. Ein identischer Moment ist **kein Beweis einer vollstaendig
  gepaarten Trade-Historie**.
* Status je Konto: Einstiege, abgeschlossene Faelle, ungeklaerte Faelle,
  EMA-Ablehnungsabfragen (nicht eindeutige Signale!), realisierter
  Modell-Nettoeffekt nach angenommenen Kosten und offener markierter
  Spot-Proxy-Kontostand.
* Ob je mindestens 30 vollstaendig beobachtete Modellabschluesse
  ohne ungeklaerte Ausgangsdaten und ohne Neustart-Epochen vorliegen;
  dann erst `descriptive-review-required`, niemals eine automatische
  Siegerwahl.
* Beobachtungsluecken, ungleiche Kontostarts und Neu-Epochen sperren
  automatische Vergleiche. Unvollstaendige/fehlende Konten werden
  nicht ausgedacht.

Begrenzung: Es fehlen verifizierte KO-Produkt-Geld-/Brief-Kurse, reale
Broker-Ausfuehrungen, externe Finanzierungskosten und historisch
gepaarte Original-Trade-Ketten. `strategyWinnerConfirmed`,
`productNetVerified` und `historicalTradePairingVerified` bleiben
ausdruecklich false. Der Bericht veraendert keine Paper-Salden.

Der zuletzt vollständig dokumentierte **aktuelle Epochen-Ausstieg**
wird mit Richtung, Modell-Einstiegs-/Ausstiegszeit, originalen Quellen-
Zeitstempeln, beobachtetem Ausstiegsgrund und Kosten-bereinigtem
Spot-Proxy-Modellergebnis gezeigt. Ungueltige/unklare Ereignisse werden
als fehlend, nie als Gewinn oder Broker-Ausfuehrung dargestellt.
