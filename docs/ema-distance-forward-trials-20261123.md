# Gold-EMA-Abstand: drei neue prospektive Modellkonten (23.11.2026)

Die bisherigen Echtgeld-/Broker- und 15 Paper-Konten bleiben unveraendert.
Auch die zwei bereits laufenden unabhängigen Konten `early800` und
`flex1000` behalten ihre Salden, Eintritte, Exits und Historie.

Beim **ersten Original-Spot-Tick nach Aktivierung** entstehen gemeinsam drei
**neue** isolierte 1.000-EUR-Schattenkonten. Kein Backfill, keine historischen
fiktiven Einstiege: die beim Start schon geschlossene Signalkerze ist nicht handelbar; erst eine danach schliessende Originalkerze darf einen neuen Fall oeffnen. Alle verwenden dasselbe originale XAU/USD-Spot-Signal aus
120 geschlossenen 1m-Kerzen und kausal daraus aggregierte geschlossene 5m-Kerzen:

| Profil | Einziger Unterschied: EMA-20-Abstand |
| --- | --- |
| `ema_fixedpct1000` | maximal 0,5 % vom Preis (starre Prozentgrenze) |
| `ema_fixedatr1000` | maximal 1,5 × ATR(14) der 5m-Kerzen (konservativer fester Multiplikator) |
| `ema_adaptiveatr1000` | 1,5 / 2,0 / 2,5 × ATR(14) je nach bestaetigter Trendstaerke |

Die dynamische Schwelle wird nur bei einem passenden EMA-20-Trend erhoeht.
Massgebend ist die gleichgerichtete Steigung des 5m-EMA-20 in den letzten
drei abgeschlossenen 5m-Schritten: ab 0,25 ATR auf 2,0 ATR, ab 0,50 ATR
auf 2,5 ATR. Unbestaetigter, flacher oder widerspruechlicher Trend bleibt
auf 1,5 ATR. Alle Berechnungen verwenden nur zu Signalzeit verfuegbare
abgeschlossene Originalkerzen. Die bestehende `flex1000`-Simulation mit
konstant 2,5 ATR ist ein zusaetzlicher, aber nicht zeitgleich gestarteter
Referenzfall.

Gleich gehalten: Startkapital, Expositionsgrenze 50 %, 1 % rechnerisches
Risiko pro Trade, Tagesverlustgrenze 3 %, max. 5 Stunden Haltedauer,
gleiches LONG/SHORT-Signal, 1,2 ATR Stopdistanz, 1,8R Ziel,
kein Einstieg bei bestaetigtem Gegensignal, 1,2 ATR max. Kursabstand von
der geschlossenen Signalkerze, 3-Minuten-Cooldown und nur das bestehende
Intraday-Handelsfenster. Modellannahme: 5x Spot-Proxy, 0,6 % variable
Roundtripkosten plus 2 EUR je abgeschlossener Position; keine belegten
Emittenten-/DEGIRO-Bid/Ask- oder tatsaechlichen KO-Gewinne.
Datenluecken >90 s machen offene Faelle unbewertbar, nicht profitabel.
Fehlende/frueheste Daten, Gegenrichtung oder zu hoher EMA-Abstand
bleiben echte Ausschlussgruende. Keine Echtorders, keine neuen
kostenpflichtigen Dienste oder automatische Uebernahme der besten Strategie.

Beurteilung erst anhand gleicher prospektiver Beobachtungsfenster:
Eintritte, abgeschlossene Ausstiege, blockierte EMA-Abfragen,
Modell-Nettogewinn **nach angenommenen Kosten**, maximaler Rueckgang,
Ausfallfaelle, LONG-/SHORT-Verteilung und Entwicklung der Salden.
Ein "bester" Ansatz wird erst nach ausreichend unabhaengigen,
vollstaendig beobachteten Faellen aus Kalibrierung und spaeterer
Validierung beurteilt. Ohne Produkt-Geld/Briefpreise bleibt
`productProfitVerified=false` und `strategyWinnerConfirmed=false`.

Die seit 23.11. vorhandene Quarantaene-Funktion fuer Datenluecken ist erhalten: unklare
Positionen werden nicht als Gewinn verbucht. Isolierte Neu-Epochen fuehren
frisches fiktives Kapital und archivierbare, als unklar gekennzeichnete Altfalle.
Renditen ueber diese Epochen hinweg sind nicht ungeprueft vergleichbar.
