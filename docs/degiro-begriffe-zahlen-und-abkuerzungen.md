# Bob · DEGIRO-Begriffe, Abkürzungen und Zahlen

**Stand:** 21.11.2026. Lesewörterbuch für die bereits freigegebene Produkt-/Goldlisten-Erfassung. Die Beobachtung eines Kürzels ist weder ein Emittentenbeleg noch ein handelbarer Echtzeitkurs.

## Identität und Produktarten

| Darstellung | Bedeutung nur im passenden Kontext | Bob-Regel |
| --- | --- | --- |
| ISIN | International Securities Identification Number (12 Zeichen incl. Prüfziffer) | Exakte ISIN und Prüfziffer validieren; nie eine WKN, Symbolnummer oder Titel als Ersatz verwenden |
| WKN | Deutsche Wertpapierkennnummer, sechs Zeichen | Eigene Identitätsart; aus einer zufällig ähnlichen WKN niemals die ISIN erraten |
| Symbol, Ticker | Vom Listing vergebene Kennung, nicht zwingend ISIN | Zuordnung nur nach separater verifizierter Symbol-ISIN-Paarung |
| SG, Société Générale, BNP, BNP Paribas | Emittent | Emittent muss zur Originalzeile und zum belegten Handelsplatz passen |
| Future, COMEX, Spot, XAU | Mögliche **unterschiedliche** Basiswertkontexte | Ein Future-Gold-Produkt ist nicht automatisch ein Spot-Hebelprodukt |
| Call, Long; Put, Short | Richtungswörter | Widersprüchliche Angaben blockieren die Zuordnung |
| Turbo, Turbo BEST, Knock-Out Warrant, Unlimited, Mini-Future | Produktfamilien/-bezeichnungen | Bedingungen je ISIN prüfen; BEST ohne explizite Daten ist keine mathematische Garantie |
| Faktor, Factor, Constant Leverage | Faktorprodukt, nicht automatisch Turbo/KO | Als Originalzeile mit eigener Identität dokumentieren, aus aktiver Turbo-/KO-Auswahl ausschließen |
| Open End, Unlimited | Keine feste reguläre Endfälligkeit im Namen | Kündigungsrechte und KO-Bedingungen trotzdem beim Emittenten prüfen |

## Emittenten-/Titelbezogene Produktfelder

| Anzeige | Interpretation | Was ausdrücklich **nicht** erlaubt ist |
| --- | --- | --- |
| BAR / Barriere / KO-Schwelle / KO-Level (SG-Gold-Titel) | Angezeigte Barriere/Knock-out-Schwelle | Niemals Geld/Brief, Order-Stop oder Spotkurs daraus ableiten |
| SL / Stop-Loss-Level (BNP-Unlimited-Gold-Titel) | Angezeigtes Knock-out-/Stop-Loss-Niveau des Produkts | Nicht mit einem selbst eingetragenen Stop-Loss-Auftrag verwechseln |
| BP / Basispreis / Strike (SG-Gold-Titel) | Angezeigter Basispreis | BP ist außerhalb des Produkttitels mehrdeutig, z. B. Basispunkte |
| STR / Strike / Basispreis (BNP-Gold-Titel) | Angezeigter Basispreis/Strike | Nicht automatisch identisch mit SL |
| Bv / Bezugsverhältnis / Ratio (SG-Titel) | Quotient-/Nennerangabe des Bezugsverhältnisses | „Bv 10“ ist **kein** 10-facher Hebel |
| R / Ratio (BNP-Titel) | Im Kontext des BNP-Produkts angegebener Verhältnisnenner | „R“ als grünes Oberflächenbadge ist kein Ratio-Beleg; „R 1“ in Faktorprodukt ist keine KO-Freigabe |
| LV / Hebel / Leverage | Nur ausdrücklich beschrifteter, im richtigen Produktdetail sichtbarer Hebel | Kein Rechenersatz durch Chartzahlen; eine sichtbare LV ist keine bestätigte aktuelle Quelle |
| 10 bei „Bv 10“ oder „R 10“ | Häufig Verhältnisnenner 10 (in den beobachteten Produkten 1/10) | Ohne Emittentenbeleg und Basiswert-/Währungskontext nicht blind in einen Produktpreis umrechnen |

## Produktkurse, Marktstatus und Oberfläche

| Anzeige | Bedeutung | Vertrauensgrenze |
| --- | --- | --- |
| Geld / Bid / Bid Price | Auf dem Produktbild angezeigter Geldkurs | Kein Benutzer-Kaufkurs, keine Ausführungszusage |
| Brief / Ask / Ask Price | Angezeigter Briefkurs | Kein Garantiepreis für Verkauf oder Ausführung |
| Zuletzt / Last / Last Price | Letzte angezeigte Preisfeststellung | Darf Geld und Brief **niemals** ersetzen |
| Eröffnung / Hoch / Tief / Schluss / 12M High / 12M Low | Historische Kennzahlen | Niemals für aktuelle Geld-/Briefkurse verwenden |
| Geld Vol., Brief Vol.; K (Tausend), M (Millionen) | **Stück-/Volumengröße nur auf beschrifteter Volumenzeile** | 20K wird nicht zu 20.000 Euro |
| Spread | Differenz zwischen separat belegtem Brief und Geld | Marktverfügbarkeit, Gebühren, Hebel und Handelbarkeit nicht aus dem Spread ableiten |
| K / V im Suchergebnis; KAUF / VERKAUF auf Detailseite | Bedienknöpfe | Keine Kurse; Bob löst daraus keine Aufträge aus |
| „—“, „–“, „-“, n/a, „No data available“ | Wert nicht angezeigt/unverfügbar | Kein Nullkurs und kein zuletzt bekannter Kurs als Ersatz |
| OTC, Börse, Handelsplatz, Venue | Anzeige einer möglichen Handelsort-/Emittentenbezeichnung | Keine DEGIRO-Kontofreigabe oder Swiss-DOTS-Brokerberechtigung |
| EUR, CHF, USD | Angezeigte Währung | Konto-CHF oben ist nicht automatisch Produktwährung |
| Datum/Uhrzeit bei „Zuletzt“ | Anzeigedatum/-zeit laut DEGIRO | Nicht die Upload-, Handy- oder Empfangszeit; Zeitzone separat prüfen |
| G/V, Tag G/V, Gesamt G/V | Gewinn/Verlust **des Kontos** | Darf niemals als Produktpreis oder Produkt-Risikoquelle gelesen werden |
| Grün „R“, „J“ als kleine Badges | Ungeklärte UI-Abkürzungen ohne unabhängigen Feldbeleg | Keine errechneten Bedeutung, handelbare Kennzeichnung oder Kursquelle erfinden |

## Zahlen- und Schreibweisen

- \`€ 32,92\` und \`EUR 32.92\`: decimal-value 32,92 auf der **eindeutig zugeordneten** Kurszeile. Kein FX-Abgleich.
- \`0,001\`: echte dargestellte letzte Preisnotierung möglich; niemals als Geld-/Briefpreis übernehmen, wenn dort \`—\` steht.
- \`3883.48\`, \`3.883,48\`, \`3,883.48\`: normalisierte Zahlengrammatik nur für ein ausdrücklich beschriftetes Produktfeld; nicht aus unbeschrifteten Diagrammbeschriftungen extrahieren.
- \`LV 9.99\`: angezeigter Hebel 9,99, während \`Bv 10\` Verhältnisnenner 10 ist. Der aktuelle Produktpreis bleibt eine separate Quelle.
- \`20K\` auf einer mit \`Geld Vol.\` oder \`Brief Vol.\` beschrifteten Zeile: 20.000 Volumeneinheiten. Nicht „20.000 CHF“.
- \`0,00%\`, \`+/-\`, \`YTD +/- %\`: prozentuale Änderung, keine Geld-/Briefquote.
- Keine automatische Dezimalreparatur bei \`O/0\`, \`I/1\` oder Bindestrichen in Geld/Brief/KO. Allenfalls eine getrennt dokumentierte, prüfzifferbestätigte **ISIN**-OCR-Korrektur nach der bestehenden strengen Identitätsregel.

## Technische Integration

- \`DegiroVocabulary.kt\`: kontextbegrenzte label- und mengenbezogene Interpretation; nicht handelbare Textnormalisierung.
- \`QuoteLayout.kt\` und \`ProductScreenEvidence.kt\`: Alias-Geld/Brief/Zuletzt mit ausdrücklich beschrifteten Zahlen und Produktwährung; keine K-/V-Schaltflächen, Kontowerte, undefinierte Volumina oder nicht vorhandene Kurse.
- \`degiro_assistant.js\`: issuer-spezifische BAR/BP/Bv gegenüber SL/STR/R; eine erkannte Ratiokennung wird nie automatisch zum Hebel. Die Originalzehn-, Dokumentations- und Faktorfilter bleiben unverändert.
- Wenn ein Feld unbekannt oder widersprüchlich ist: Roh-Anzeige erhalten, Interpretation \`unknown\`, gezielt nachlesen statt frei raten. Quellenzeiten, ISIN, handelbare Kurse, Stop, Ziel und Handelsfreigaben bleiben getrennte Vertrauensebenen.

## Quellen

- DEGIRO, „Wie suche ich nach einem Produkt?“: https://www.degiro.ch/helpdesk/de/handelsplattform/verwendung-der-handelsplattform/wie-suche-ich-nach-einem-produkt
- DEGIRO, „Was sind Hebelprodukte?“: https://www.degiro.de/anlagekenntnisse/hebelprodukte
- DEGIRO, „Was bedeuten die verschiedenen Kennzahlen auf meinem Konto?“: https://www.degiro.ch/helpdesk/de/handelsplattform/was-bedeuten-die-verschiedenen-kennzahlen-auf-meinem-konto-0
- Deutsche Börse, „WKN“: https://live.deutsche-boerse.com/en/know-how/glossary/wkn
- SG-/BNP-Kürzel und konkrete Darstellung: aus den vom Nutzer bereitgestellten DEGIRO-Goldproduktbildern vom 21.11.2026, keine behauptete allgemeingültige Emittenten-Kodiernorm.
