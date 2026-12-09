# Bob: offene Aufgaben und belastbarer Abschlussstand

Stand der Bestandsaufnahme: 9. Dezember 2026. Repository: `ichrob/gold-dashboard1`.

## Zählweise

Die Bestandsaufnahme umfasst **39 offene GitHub-Issues**. Mehrere Issues enthalten große Funktions- und Abnahmebündel. Ein integrierter Teilfix schließt deshalb nicht automatisch ein ganzes Issue. Pull Requests sind Umsetzungsschritte derselben Arbeit und werden nicht zusätzlich als Aufgaben gezählt.

Während der Abnahme entstand zusätzlich [#2617](https://github.com/ichrob/gold-dashboard1/issues/2617) durch einen fehlgeschlagenen Hauptstand-Build; damit stieg der aktuelle Zähler vorübergehend auf **40**. Die ursprünglichen 39 Fachaufgaben bleiben davon getrennt. Der neue Vorfall wird erst nach Ursachenbehebung, erfolgreicher CI, Sicherheitsprüfung und Live-Abnahme abgeschlossen.

Die getrennte CodeQL-Liste zeigte **59 offene Meldungen auf main** (4 kritisch, 51 hoch, 4 mittel). Das sind Hinweise des statischen Analysators und keine pauschal bestätigten 59 Produktfehler. Fundstellen werden nach Quelle, Verarbeitung und tatsächlichem Ziel geprüft. Der neue PR-Befund #71 betrifft zusätzlich die Handy-Diagnose und wurde im korrigierten PR-Head erneut geprüft.

## Bereits belegter Teilabschluss

- **Auftragsjournal:** PR #2614 ist in Main `3b5f14f50c0b4ed05ae8c30367e1fd35a9b9df39` integriert. Gleichzeitige kurze SQLite-Schreibvorgänge teilen eine begrenzte Sperrzeit; auch COMMIT erhält nur das verbleibende Zeitbudget. Keine automatische Wiederholung von KI- oder Netzwerkaufträgen.
- **CI des Journals:** 102 Entwicklerzentralen-Tests, 18 Pakettests und vollständige Haupt-CI erfolgreich. Sechs gezielte Sperr-/Parallelitätsprüfungen liefen zusätzlich auf dem vorhandenen Android-Gerät erfolgreich. Der zuvor versuchte vollständige Gerätesatz überschritt sein Zeitbudget und wird nicht als bestanden gewertet.
- **Geräteinstallation:** Das korrigierte Journalmodul wurde mit Quellen-/Dateiprüfsumme und Sicherung installiert. Die Übernahme durch den laufenden Vordergrundprozess erfordert den angekündigten Neustart der lokalen Zentrale. Installation ist kein Neustartnachweis.
- **Precision-Abfrage:** PR #2615 entfernt nur das ungenutzte `chartHistory` aus der für die Richtlinienprüfung übertragenen JSON-Projektion. Fachliche Auswahl, Reihenfolge, Originaldaten und Berichte bleiben erhalten. Der echte PostgreSQL-CI-Test und die vollständige CI bestanden; daraus wird keine bereits gemessene allgemeine RAM-/Timeout-Heilung abgeleitet.
- **Handy-Diagnose:** PR #2610 ist in Main `50673843621d8af4e8673141b33497bae15f1b10` integriert. Die vollständige PR-CI, 53 Android-Gerätetests, der APK-Build und der gesonderte CodeQL-Ergebnischeck waren erfolgreich. Die Korrektur ergänzt einen festen Unterbrechungsgrund und eine einmalige, authentifizierte Fähigkeitsquittung. Ein älterer Server erhält weiterhin das bestehende Format. Der CodeQL-Befund zum Paketnamenparser ist durch eine lineare ASCII-Prüfung mit unveränderter Grammatik korrigiert.
- **Ressourcenbelege / #2617:** Zwei gültige Messungen mit derselben Millisekunde kollidierten am bisherigen Zeitstempel-Primärschlüssel. Eine getrennte `sample_id` erhält jeden ursprünglichen Zeitwert. Bestehende v2-Messwerte werden atomar übernommen; v1-Altbelege bleiben unqualifiziert archiviert. Die Aufbewahrung bleibt nach Originalzeit geordnet und auf 256 Einträge begrenzt. 14 gezielte SQLite-Runtimetests einschließlich Migration, Rollback, Zeitgleichheit, Zeitrücksprung und unveränderter Abnahmegates bestanden offline. Eine Live-Reparatur wird erst nach der abschließenden Freigabe behauptet.
- **CI-Isolation:** Ein Test der FX-Reserve verwendet eine eigene Modulinstanz, damit ein paralleler Hintergrundtest seine Sperre nicht beeinflusst. Produktions-FX-Verhalten wurde dabei nicht verändert.

## Offene Issues und Abschlussbedingung

| Bereich | Issue | Gegenstand | Was zum vollständigen Abschluss fehlt |
|---|---:|---|---|
| Betrieb und Speicher | [#1001](https://github.com/ichrob/gold-dashboard1/issues/1001) | Datenbanklast und Zeitüberschreitungen | Natürliche Lastreihe und fachlich gleiche Query-Ergebnisse; die Precision-Projektion allein beweist keine vollständige Ursachenbehebung. |
| Betrieb und Speicher | [#1329](https://github.com/ichrob/gold-dashboard1/issues/1329) | Speicherrotation und Wiederherstellung | Aktuelle Originalmessung des physischen Volumens und zulässige Versionsvorbedingung vor Löschung. |
| Betrieb und Speicher | [#1231](https://github.com/ichrob/gold-dashboard1/issues/1231) | Archiv-/Bildspeicherpilot | Beleg eines erlaubten zusammenhängenden Piloten; vorhandene Restore-Ergebnisse nicht künstlich wiederholen. |
| Betrieb und Speicher | [#1257](https://github.com/ichrob/gold-dashboard1/issues/1257) | Qualitätsabdeckung der Speicherbereiche | Fehlende fachliche Vergleichsfälle der zwölf Prüfumfänge. |
| Betrieb und Speicher | [#2314](https://github.com/ichrob/gold-dashboard1/issues/2314) | Cloudflare-D1-Zugriffe | Natürliche Tagesreihe unter dem vereinbarten Schreibziel bei unverändertem Inhalt. |
| Betrieb und Speicher | [#785](https://github.com/ichrob/gold-dashboard1/issues/785) | Timeout- und Kandidatennachweise | Passende echte Kandidaten-/Zulassungsbelege; Transporterfolg allein genügt nicht. |
| Betrieb und Speicher | [#2084](https://github.com/ichrob/gold-dashboard1/issues/2084) | Bild- und PDF-Lesepfade | Vollständiges Inventar der System-/Transitivreihen und natürlicher Server-Decodierbeleg. |
| Betrieb und Speicher | [#2404](https://github.com/ichrob/gold-dashboard1/issues/2404) | Transfer- und Archivvolumen | Monatsziel und Reduktion tatsächlicher Doppelhaltung belegen. |
| Betrieb und Speicher | [#940](https://github.com/ichrob/gold-dashboard1/issues/940) | Regelmäßiger Statuslauf | Mehrere natürliche Zeitsteuerungsläufe; ein einzelner erfolgreicher Lauf reicht nicht. |
| Forschung und Simulation | [#2310](https://github.com/ichrob/gold-dashboard1/issues/2310) | Externes Classic-Eingangspaket | Freigegebene Originalproduktquelle und vollständige acht Profile außerhalb zusätzlicher Render-Forschungslast; danach natürliche Takt-/Neustartbelege. |
| Forschung und Simulation | [#2580](https://github.com/ichrob/gold-dashboard1/issues/2580) | Historischer Fünfjahresvergleich | Kausale Original-Minutenhistorie, Kalender/Kosten, eingefrorener Bob-Adapter und unabhängiger Vergleich. |
| Forschung und Simulation | [#2583](https://github.com/ichrob/gold-dashboard1/issues/2583) | AURUM-Qualitätsfreigabe | Originalfaktoren, unabhängige Rückhalteprüfung und messbarer Vorteil; bisher keine qualifizierte Freigabe. |
| Forschung und Simulation | [#1891](https://github.com/ichrob/gold-dashboard1/issues/1891) | Frühwarnprüfung mit sechs Armen | Vollständige fachliche Ergebnisse über den vorgesehenen Horizont. |
| Forschung und Simulation | [#1061](https://github.com/ichrob/gold-dashboard1/issues/1061) | Erweiterte Forschungsquellen | Noch offene Originaldaten-/Rechenbelege; stillgelegte frühere Studien nicht neu starten. |
| Forschung und Simulation | [#2399](https://github.com/ichrob/gold-dashboard1/issues/2399) | Native Handyforschung | Tatsächlicher Jobabschluss, Bericht, Ringzustand und Neustartbeleg. |
| Forschung und Simulation | [#1421](https://github.com/ichrob/gold-dashboard1/issues/1421) | Historische Ergebniszuordnung | Vollständige Einstiegs-/Ausstiegs- und Nettokostenbelege. |
| Forschung und Simulation | [#1541](https://github.com/ichrob/gold-dashboard1/issues/1541) | Neue prospektive Originalfälle | Natürlich neu entstehende Ein- und Ausstiegsfälle; keine erfundenen Abschlüsse. |
| Forschung und Simulation | [#2071](https://github.com/ichrob/gold-dashboard1/issues/2071) | Forschungsarchiv und Fortsetzung | Archiv-/Wiederherstellungs-/Äquivalenz- und Gerätebelege unter bestehender Speicherpause. |
| Forschung und Simulation | [#2024](https://github.com/ichrob/gold-dashboard1/issues/2024) | Vergleich zweier Arme | Jeweils erforderliche abgeschlossene Originalfälle. |
| Forschung und Simulation | [#2190](https://github.com/ichrob/gold-dashboard1/issues/2190) | Stop-/Ergebnisanzeige | Natürlicher Positionswechsel am Gerät und zugehörige Paper-Ergebnisse. |
| Bob Handy | [#2117](https://github.com/ichrob/gold-dashboard1/issues/2117) | Leserstart und PIN-Unterbrechung | Erfolgreicher tatsächlicher Leselauf; die neue Unterbrechungsdiagnose erklärt Fehler, ersetzt diesen Nachweis aber nicht. |
| Bob Handy | [#1206](https://github.com/ichrob/gold-dashboard1/issues/1206) | Aufgeschobene Leser-Details | Alte Detailaufgaben und archivierte technische Quittungen getrennt auflösen. |
| Bob Handy | [#2110](https://github.com/ichrob/gold-dashboard1/issues/2110) | Briefkurs-Aktualisierung | Gerätebeleg vom gültigen älteren Listeneintrag bis zur aktualisierten Detailansicht. |
| Bob Handy | [#2216](https://github.com/ichrob/gold-dashboard1/issues/2216) | Vollständige Sperrverwaltung | Noch fehlende Modulabdeckung und echter Anwenden-/Rücksetzen-Nachweis. |
| Bob Handy | [#2187](https://github.com/ichrob/gold-dashboard1/issues/2187) | Passiver Produktlesepfad | Schweizer Layout und tatsächlicher passiver Produktnachweis. |
| Bob Handy | [#2410](https://github.com/ichrob/gold-dashboard1/issues/2410) | Abschluss und Zustellung | Natürlich eintretender vollständiger Verkaufs-/KO-Abschluss sowie Zustellquittung; keine Testorder. |
| Produktquellen | [#1828](https://github.com/ichrob/gold-dashboard1/issues/1828) | Originale Produkt-/Kursbelege | Unabhängige ursprüngliche Gültigkeits-/Kurszeiten und vollständige Quellenbelege. |
| Produktquellen | [#1827](https://github.com/ichrob/gold-dashboard1/issues/1827) | Originale Produkt-/Kursbelege | Unabhängige ursprüngliche Gültigkeits-/Kurszeiten und vollständige Quellenbelege. |
| Produktquellen | [#726](https://github.com/ichrob/gold-dashboard1/issues/726) | Originale Produkt-/Kursbelege | Vertrags-/KO-/Geld-Brief-Nachweise gemäß Einzelissue. |
| Produktquellen | [#724](https://github.com/ichrob/gold-dashboard1/issues/724) | Originale Produkt-/Kursbelege | Vertrags-/KO-/Geld-Brief-Nachweise gemäß Einzelissue. |
| Produktquellen | [#1531](https://github.com/ichrob/gold-dashboard1/issues/1531) | Originale Produkt-/Kursbelege | Historische Originalnachweise gemäß Einzelissue; technische Analysevollständigkeit genügt nicht. |
| Entwickler und Diagnose | [#2139](https://github.com/ichrob/gold-dashboard1/issues/2139) | Entwicklerzentrale | Auftragsverlauf und gleichzeitige Abschlüsse sind bearbeitet; übrige KI-/Ausführungsfähigkeiten einzeln nachweisen. |
| Entwickler und Diagnose | [#794](https://github.com/ichrob/gold-dashboard1/issues/794) | Nachweis aller Prüfbereiche | Jeden vorgesehenen Bereich auf konkreten Build und tatsächliche Ausführung zurückführen. |
| Anbieter und Zugriffe | [#1497](https://github.com/ichrob/gold-dashboard1/issues/1497) | Unabhängiger KI-Prüfzugang | Separater autorisierter Zugang und vollständige Prüfung; ein teilweiser öffentlicher PR-Kommentar genügt nicht. |
| Anbieter und Zugriffe | [#1646](https://github.com/ichrob/gold-dashboard1/issues/1646) | Quellenzugang und Kontingente | Lizenz-/Quoten-/Zugriffsbedingungen des Originalanbieters erfüllen. |
| Anbieter und Zugriffe | [#1749](https://github.com/ichrob/gold-dashboard1/issues/1749) | Quellenzugang und Kontingente | Verfügbaren erlaubten Originalzugang belegen; keine neue kostenpflichtige Quelle aktivieren. |
| Orderfunktionen | [#1284](https://github.com/ichrob/gold-dashboard1/issues/1284) | Manueller Orderentwurf | Manueller Eigentümerablauf am Gerät; keine automatische reale Order. |
| Orderfunktionen | [#1286](https://github.com/ichrob/gold-dashboard1/issues/1286) | Autorisierte Broker-API | Tatsächlich autorisierte geeignete API und vollständige technische Abnahme; DEGIRO bleibt manuell. |
| Marktdaten | [#2490](https://github.com/ichrob/gold-dashboard1/issues/2490) | Marktdaten und DMI | Natürliche Quellen-/Tageswechsel- und historische Prüfungen nach dem bereits integrierten Codefix. |

## Was nicht als Abschluss zählt

Ein gespeicherter Wartungstest mit `model_called: false` beweist Speicherung und späteres Lesen, aber keine KI-Inferenz. Ein HTTP-200 oder ein vorhandenes Modell beweist ebenfalls keine vollständige KI-Aufgabe. Eine veröffentlichte APK beweist keine Installation am Gerät. Ein grüner Build beweist keine gewinnbringende Handelsstrategie, Originaldaten-Vollständigkeit oder reale Brokerfreigabe.

Ausstehende echte Geräte-, Quellen- oder natürliche Langzeitbelege werden weder synthetisch ersetzt noch durch Schließen des Issues verdeckt. Es werden keine realen Orders ausgelöst und keine kostenpflichtigen Dienste oder zusätzlichen Forschungsarbeiten auf Render aktiviert.

## Originale Umsetzung und Prüfprotokolle

- [Journalkorrektur #2614](https://github.com/ichrob/gold-dashboard1/pull/2614)
- [Veröffentlichter Entwicklerstand](https://github.com/ichrob/gold-dashboard1/releases/tag/bob-entwickler-3b5f14f50c0b4ed05ae8c30367e1fd35a9b9df39)
- [Precision-Abfrage #2615](https://github.com/ichrob/gold-dashboard1/pull/2615)
- [Handy-Diagnose #2610](https://github.com/ichrob/gold-dashboard1/pull/2610)
- [Eingabegrenzen und Parserkorrekturen #2616](https://github.com/ichrob/gold-dashboard1/pull/2616)
- [Getrennte CodeQL-Befundliste](https://github.com/ichrob/gold-dashboard1/security/code-scanning)

## Einordnung der statischen Sicherheitsmeldungen

Die folgende Zuordnung wurde anhand der Originalfundstellen und des Codes auf Main `3b5f14f50c0b4ed05ae8c30367e1fd35a9b9df39` geprüft. Sie ersetzt keine erfolgreiche CodeQL-Auswertung des späteren integrierten Builds. Es wurden keine Regeln deaktiviert, Warnungen im Code unterdrückt oder GitHub-Befunde pauschal verworfen.

### Konkrete Korrekturen

- **#49, #69, #70:** Feste zulässige OAuth-/Kerzen-/H1-Archivpfade werden unmittelbar vor dem Netzwerkaufruf ausgewählt. Die bisherigen festen Origins und Redirect-Sperren bleiben bestehen.
- **#51:** Der eigentliche Anhangabruf kontrolliert die Zieladresse. API-Zugangsdaten sind ausschließlich am exakten autorisierten Postfach-/Anhangsendpunkt zulässig. Signierte Download-URLs behalten ihre Bytes; DNS wird einmal aufgelöst, nicht öffentliche Adressen werden verworfen, der Socket wird an diese geprüfte Adresse gebunden. Standard-TLS mit dem ursprünglichen Hostnamen bleibt aktiv; Redirects und Proxytunnel werden abgelehnt.
- **#60:** Unsichtbarer Kommentar-/Script-/Style-Text konnte eine fehlende JSON-Einheit fälschlich ersetzen. Ein Standard-HTMLParser und nachgestellte Originalfehlerfälle sichern die sichtbare Feinunzen-Angabe. Identität, Originalzeit und fachliche Kursfreigaben bleiben unverändert.
- **#2, #3:** Dynamische Trade-Hinweise werden mit Textknoten dargestellt. Markup in einer Währungsanzeige oder Warnung wird nicht mehr als HTML interpretiert. Zwei angrenzende dynamische Stop-Hinweise nutzen denselben Pfad.
- **#47, #48:** Steuerzeichen in Antwort-Headern bzw. reflektierter Origin werden vor der Ausgabe abgelehnt.
- **#33:** Nachrichten an den Service Worker müssen von derselben Origin stammen, bevor sie Einstellungen oder Aktualisierung auslösen.
- **#1, #32:** Ein wirkungsloser Ersatz und eine irreführende Regex-Alternation wurden explizit formuliert. Die bisherige OCR-/Emittenten-Semantik bleibt dabei erhalten.

- **#36, #41, #43, #44, #45:** Die doppelte Zuordnung derselben Leerraumfolge bei XAU/USD entfällt. Zulässige Schreibweisen, Unicode-Leerraum, Trefferpositionen und Originalzeiten bleiben gleich. Lange negative Eingaben werden im zeitlich begrenzten Kindprozess geprüft.
- **#55, #68:** Ein fester Appentwurfs-Delimiter und ein segmentweiser Dateifilter ersetzen mehrdeutige Regex-Suchen; bestehende Fach- und Dateizugriffsgrenzen bleiben erhalten.
- **#38–#40 sowie zusätzlich gefundene Mehrdeutigkeit:** Der E-Mail-Parser vermeidet mehrfach zugeordneten Leerraum. Benachbarte doppelte Mengen-/Preislabels werden jetzt vollständig gezählt und als unvollständig abgelehnt. Die sonstigen gültigen Einzelbelege bleiben lediglich zur Prüfung vorgemerkt; keine aktive Order entsteht.

### 37 begründete Kontextfehlalarme, unveränderte Schutzmechanismen

| Fundstellen | Prüfung und begrenzte Einordnung |
|---|---|
| #66, #5 | `build_cloudflare_background.py` und `background_analysis.js` extrahieren bekannten eigenen Code aus dem festen versionierten `Bob.html`. Eingehendes Analyse-JSON ersetzt weder Datei noch Quelltext. Die Funktionen bieten keine HTML-Sanitisierung an. |
| #35, #34 | Extraktion aus versionierten Python-PANEL-Konstanten ausschließlich für Syntax-/UI-Tests. |
| #59, #58, #57, #27, #26, #25, #24, #23, #22, #21, #20, #19, #17, #16, #15, #14, #13, #12 | Node-Testprogramme lesen festes `Bob.html` für VM-/Syntaxprüfungen; kein Vertrauensentscheid über fremdes HTML. |
| #62, #8, #9, #6, #7 | Browser-Testprogramme rendern eine feste PANEL-Konstante, setzen Test-Mocks und führen danach bewusst das extrahierte Originalskript aus. Feindliche Testdaten prüfen gesondert die wirklichen Anzeigepfade. |
| #31, #30, #29, #28 | Prüfungen auf eine verbotene feste alte Quell-URL, einen erwarteten Referenzlink, einen festen Hilfelink bzw. einen sichtbaren Markennamen. Keine Host-Autorisierung durch Substring-Suche. |
| #37, #42 | Die Satzmuster arbeiten im tatsächlich verwendeten normalisierten Text bzw. mit unmittelbar vorausgehendem Satzzeichen. Eigene Skalierungsprüfungen bis 200.000 Zeichen und unabhängiger Code-Review bestätigen lineares Verhalten; Satzgrenzen und Quellenoffsets bleiben unverändert. |
| #46 | Der HMAC-SHA256-Wert dient einem kleinen flüchtigen Erfolgs-Cache mit pro Prozess zufälligem 32-Byte-Schlüssel und Bindung an den aktuellen gespeicherten Hash. Die echte Passwortprüfung bleibt PBKDF2 mit 600.000 Iterationen. Fehlversuche werden nicht zwischengespeichert. |
| #61, #64 | Absichtlich unsichere Rechte einer synthetischen Datei bzw. eines synthetischen Unterverzeichnisses innerhalb eines privaten temporären Testverzeichnisses. Die Tests belegen gerade, dass produktiver Code solche Rechte ablehnt. |
| #4 | Die konkrete Bildquelle in `video_brief.js` ist eine durch `URL.createObjectURL` erzeugte Blob-URL einer ausgewählten Datei. Am markierten `img.src`-Ziel wird keine HTML-Zeichenfolge interpretiert. Diese Einordnung gilt für genau diesen Sink, nicht pauschal für andere Bild-/HTML-Verarbeitung. |

Diese 37 Meldungen bleiben im ursprünglichen GitHub-Bestand sichtbar, solange sie dort nicht separat mit dieser Begründung triagiert wurden. Eine dokumentierte fachliche Einordnung ist keine heimliche Abschaltung der Sicherheitsprüfung.
