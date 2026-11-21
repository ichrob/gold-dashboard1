# Bobs DEGIRO-Lesewörterbuch

Stand 21. November 2026. Diese Semantik hilft bei der Erkennung, ersetzt aber weder Originalnachweise noch aktuelle Emittentenkurse.

## Identitäten und Produktformen

| Anzeige | Lesebedeutung | Grenze |
|---|---|---|
| ISIN | Zwölfstellige Wertpapierkennung mit Prüfziffer | Muss auf derselben Produktseite sichtbar sein |
| WKN | Sechsstellige deutsche Wertpapierkennung | Kein automatischer Ersatz für ISIN |
| Symbol/Ticker | Anzeige- oder Produktsymbol | Erst nach eindeutiger Zuordnung zur ISIN nutzen |
| SG, BNP | Société Générale bzw. BNP Paribas als Namens-/Emittentenhinweis | Noch keine Emittentenquote |
| Call/Long, Put/Short | Produktrichtung | Nicht als Signal oder Handelserlaubnis nutzen |
| Faktor, Factor, Constant Leverage | Faktorprodukt | Originalzeile erhalten, aus KO-/Turbo-Ranking ausschließen |

## Nur innerhalb eines zugeordneten SG-/BNP-Goldprodukttitels

| SG-Titel | BNP-Titel | Interpretation |
|---|---|---|
| BAR, Barriere | SL, Stop-Loss-Level | Angezeigte Barriere bzw. KO-Bezeichnung, keine aktuelle Validierung |
| BP, Basispreis | STR, Strike | Basis-/Ausübungspreis |
| Bv, Bezugsverhältnis | R, Ratio | Bezugsverhältnisnenner, niemals Hebel |
| LV, Leverage, Hebel | LV, Leverage, Hebel | Ausdrücklich sichtbarer Hebel |
| Open-End | Unlimited | Laufzeitbezeichnung; genaue Bedingungen nur aus Vertragsquelle |

Diese Zuordnung gilt für die beobachteten Gold-Turbo-/KO-Bauarten. Nicht jede BAR-/SL-Beschriftung in anderen Produkttypen hat dieselbe Bedeutung.

## Kurse, Mengen und Bedienelemente

| Anzeige | Interpretation |
|---|---|
| Geld, Bid, Bid Price, Bid-Preis | Angezeigter Geldkurs |
| Brief, Ask, Ask Price, Ask-Preis | Angezeigter Briefkurs |
| Zuletzt, Last, Last Price | Letzter beobachteter Kurs, kein Ersatz für Geld/Brief |
| Geld Vol., Brief Vol. | Stückvolumen; 20K = 20.000 Stück; 1,5M = 1.500.000 Stück |
| K, V, KAUF, VERKAUF | Schaltflächen; keine Kursdaten |
| G/V, +/- , YTD, Kontostand | Konto-/Performancekontext; kein Produktkurs |
| OTC / Börse / Venue | Angezeigter Handelsplatz; keine persönliche Handelsfreigabe |
| Gedankenstrich, N/A, No data available | Wert fehlt; niemals 0 oder alter Kurs |
| € 0,001 bei Zuletzt | Nur der letzte angezeigte Kurs, keine Bid-/Ask-Ergänzung |
| 32,92 und 32.92 | Dezimalnotation des belegten Feldes |
| 3.883,48 und 3,883.48 | Regional verschiedene Trennzeichen: nur im eindeutig beschrifteten Feld |
| 20/11/2026 19:28 | Sichtbare Kurszeit, deren Frische und Zeitzone separat bestätigt werden müssen |
| LV 9.99 | Sichtbarer Hebelwert 9,99, aber kein aktueller unabhängiger Emittentennachweis |
| R 10 / Bv 10 | Verhältnisnenner zehn, nicht Hebel zehn |

## Fail-closed-Regeln

Nur erkennbare Produktfelder auf der richtigen ISIN-Seite verwenden. Nie aus Konto-, Volumen-, Chart- oder Orderwerten Produktkurse ableiten. Alle zehn Originalzeilen einschließlich ausgeschlossener Faktorprodukte nachweisen, widersprüchliche Erkennungen nicht mischen. Fehlende Geld-/Briefkurse bleiben fehlend. Original- und Anzeigedatum bleiben getrennt. Das Wörterbuch löst keinerlei Echtgeldorder aus und macht keine historischen Daten zu aktuellen Kursen.

Implementiert im JavaScript-Listenparser und in den Kotlin-Dateien DegiroVocabulary, QuoteLayout und ProductScreenEvidence. Die Tests verwenden synthetische Beispiele auf Basis der sichtbaren DEGIRO-Screenshot-Formate, nicht persönliche Screenshotbytes.
