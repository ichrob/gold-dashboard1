# Bob: offene Aufgaben und belastbarer Abschlussstand

Stand des hier dokumentierten Produktivnachweises: **9. Dezember 2026, 20:09 MEZ**. Der native Leserkatalog und die Serverproduktprüfung sind als Bob Handy 11715 veröffentlicht; beide Serverdienste wurden auf den zugehörigen Stand geprüft. Die anschließend vorbereitete Cloudflare-Konfigurationsanzeige und die Korrektur der Detailquittungen haben eigene, unten getrennt benannte Auslieferungsgates. Datums- und Zeitbasis: Europe/Zurich (MEZ, UTC+1). Repository: `ichrob/gold-dashboard1`.

## Zählweise

Die Bestandsaufnahme umfasst **39 offene GitHub-Issues**. Mehrere Issues enthalten große Funktions- und Abnahmebündel. Ein integrierter Teilfix schließt deshalb nicht automatisch ein ganzes Issue. Pull Requests sind Umsetzungsschritte derselben Arbeit und werden nicht zusätzlich als Aufgaben gezählt.

Während der Abnahme entstand zusätzlich [#2617](https://github.com/ichrob/gold-dashboard1/issues/2617) durch eine Zeitstempelkollision bei Ressourcenmessungen und den dadurch fehlgeschlagenen Hauptstand-Build; damit stieg der Zähler vorübergehend auf **40**. Dieser Vorfall wurde nach Ursachenbehebung, Regression und Betriebsabnahme um **18:25:13 MEZ** abgeschlossen. Damit bleiben **39 ursprüngliche Fachaufgaben offen**. Der [Abschlussbeleg](https://github.com/ichrob/gold-dashboard1/issues/2617#issuecomment-7559869515) trennt CI, Sicherheitsprüfung, tatsächlichen Serverstand und Betriebsfunktion.

Die getrennte CodeQL-Liste enthält im zuletzt einzeln geprüften Bestand **41 offene Meldungen**. Von den ursprünglich 59 offenen Meldungen sind **20 nach den Korrekturen automatisch entfallen**. Offen bleiben **37 ursprünglich kontextuell eingeordnete Meldungen**, **die beiden geprüften Headerguards #47/#48** und **zwei neue Meldungen an Testfixtures #73/#74**. Diese Zählung ist von den 39 Fachaufgaben getrennt. Eine offene statische Meldung ist nicht automatisch ein bestätigter Produktfehler; die konkrete Einordnung und ihre Grenzen stehen unten. Es wurde nichts unterdrückt oder in GitHub verworfen.

## Belegter Serverstand

Servermain **`99a1e7f0ba7ac6d1bb08a460cacf3b250013f01b`** wurde auf beiden bestehenden Renderdiensten als live bestätigt. Die Provider-Zeitstempel gehören zu genau diesen Deployments:

| Dienst | Deployment | Live seit 9. Dezember 2026, Europe/Zurich | Originalzeit des Providers |
|---|---|---|---|
| Push | `dep-dccqd9m417fc73coj18g` | 20:07:44.261508 MEZ | `2026-12-09T19:07:44.261508Z` |
| Scanner | `dep-dccqd9m417fc73coj2cg` | 20:07:34.095264 MEZ | `2026-12-09T19:07:34.095264Z` |

Dieser Releasebeleg bestätigt den laufenden Serverstand. Die natürlichen Betriebs-, Quellen- und Gerätebelege der einzelnen Issues bleiben eigene Abschlussbedingungen.

Die [Main-CI des exakten Builds](https://github.com/ichrob/gold-dashboard1/actions/runs/48379144038) bestätigt **5.882 Python-/PostgreSQL-Tests ohne Skips**, zusätzlich 14 R2-Budgettests, 31 Journal-/Restore-/Delta-Tests und 20 echte Worker-Referenzübergänge. JavaScript-, Browser-, Build- und Release-Gates bestanden. Der reguläre [zusätzliche Zeitplanlauf](https://github.com/ichrob/gold-dashboard1/actions/runs/48380152661) auf demselben Commit bestand ebenfalls. Der [Security-Lauf des finalen PR-Heads](https://github.com/ichrob/gold-dashboard1/actions/runs/48377586555) und sein gesonderter Advanced-Security-Ergebnischeck ergaben keine neuen Meldungen durch diese Änderung. Der normale private Laufzeitabruf um **20:09:24 MEZ** bestätigte den exakten Serverbuild und die neue tatsächliche Produktprojektion; ihre ursprüngliche Auditzeit ist **19:09:05.939049 UTC**, ihre unveränderte Listenzeit **07.12., 08:30:46.469035 UTC**. Dieser begrenzte Betriebsnachweis bestätigt keine Heilung sämtlicher Quellen-, Last- oder Langzeitprobleme.

Für diesen Servermain wurde [Bob Handy 11715](https://github.com/ichrob/gold-dashboard1/releases/tag/bob-android-v11715) am **20:01:21 MEZ** signiert veröffentlicht. Der Tag zeigt direkt auf denselben Commit. Der [Signier- und Veröffentlichungsablauf](https://github.com/ichrob/gold-dashboard1/actions/runs/48380294738) prüfte Paketkennung, Berechtigungen, Version und den bestehenden Zertifikatspin. Die APK umfasst **65.412.131 Bytes**, SHA-256 `f661f7be700826d06197faf2d90c85a4d21dd04cd4eea950c73cd305495df1a6`. Die unveränderte Veröffentlichung [Bob Entwickler 21713](https://github.com/ichrob/gold-dashboard1/releases/tag/bob-entwickler-stable-v21713) wurde mit ihren vier Assets erneut gegen ihren eigenen Quellstand `374906ff424889ab0b34120502cd58e3894ec6fe` geprüft und wiederverwendet. Eine Installation von Handy 11715 auf Samsung ist noch nicht belegt.

## Bereits belegter Teilabschluss

- **Auftragsjournal:** PR #2614 ist in Main `3b5f14f50c0b4ed05ae8c30367e1fd35a9b9df39` integriert. Gleichzeitige kurze SQLite-Schreibvorgänge teilen eine begrenzte Sperrzeit; auch COMMIT erhält nur das verbleibende Zeitbudget. Keine automatische Wiederholung von KI- oder Netzwerkaufträgen.
- **CI des Journals:** 102 Entwicklerzentralen-Tests, 18 Pakettests und vollständige Haupt-CI erfolgreich. Sechs gezielte Sperr-/Parallelitätsprüfungen liefen zusätzlich auf dem vorhandenen Android-Gerät erfolgreich. Der zuvor versuchte vollständige Gerätesatz überschritt sein Zeitbudget und wird nicht als bestanden gewertet.
- **Geräteinstallation:** Am 9. Dezember um 18:36:45 MEZ wurde das vollständige Entwicklerpaket 21713 auf dem vorhandenen Handy installiert und über alle sechs Originaldateiprüfsummen bestätigt; `app.py` war noch zu ersetzen, die anderen fünf Dateien entsprachen bereits dem Paket. Die alten Programmdateien wurden zuvor privat gesichert. Datenbank und Konfiguration blieben erhalten. Die nachfolgende Prozessprüfung wurde von Android mit `PermissionError` abgewiesen; ein Neustart des Vordergrundprozesses bleibt deshalb unbestätigt. [Gerätebeleg und genaue Grenze](https://github.com/ichrob/gold-dashboard1/issues/2139#issuecomment-7560340800).
- **Precision-Abfrage:** PR #2615 entfernt nur das ungenutzte `chartHistory` aus der für die Richtlinienprüfung übertragenen JSON-Projektion. Fachliche Auswahl, Reihenfolge, Originaldaten und Berichte bleiben erhalten. Der echte PostgreSQL-CI-Test und die vollständige CI bestanden; daraus wird keine bereits gemessene allgemeine RAM-/Timeout-Heilung abgeleitet.
- **Handy-Diagnose:** PR #2610 ist in Main `50673843621d8af4e8673141b33497bae15f1b10` integriert. Die vollständige PR-CI, 53 Android-Gerätetests, der APK-Build und der gesonderte CodeQL-Ergebnischeck waren erfolgreich. Die Korrektur ergänzt einen festen Unterbrechungsgrund und eine einmalige, authentifizierte Fähigkeitsquittung. Ein älterer Server erhält weiterhin das bestehende Format. Der CodeQL-Befund zum Paketnamenparser ist durch eine lineare ASCII-Prüfung mit unveränderter Grammatik korrigiert.
- **Ressourcenbelege / #2617:** Zwei gültige Messungen mit derselben Millisekunde kollidierten am bisherigen Zeitstempel-Primärschlüssel. Eine getrennte `sample_id` erhält jeden ursprünglichen Zeitwert. Bestehende v2-Messwerte werden atomar übernommen; v1-Altbelege bleiben unqualifiziert archiviert. Die Aufbewahrung bleibt nach Originalzeit geordnet und auf 256 Einträge begrenzt. 14 gezielte SQLite-Runtimetests einschließlich Migration, Rollback, Zeitgleichheit, Zeitrücksprung und unveränderter Abnahmegates bestanden offline. Die Codekorrektur ist im oben belegten Servermain enthalten; vollständige Main-CI, Security und der datierte Betriebsnachweis erlaubten den Abschluss des ursprünglichen CI-Vorfalls. Eine externe Classic-Aktivierung ist daraus nicht abgeleitet.
- **CI-Isolation:** Ein Test der FX-Reserve verwendet eine eigene Modulinstanz, damit ein paralleler Hintergrundtest seine Sperre nicht beeinflusst. Produktions-FX-Verhalten wurde dabei nicht verändert.

## #2216: veröffentlichter nativer Leserkatalog

Für die Sperrverwaltung ist der native Leserkatalog über [PR #2618](https://github.com/ichrob/gold-dashboard1/pull/2618) integriert und als Bob Handy 11714 veröffentlicht. Der Merge-Commit ist `cdbe2ced00328925b496e0103322e14fa42bfcc5`. Die [vollständige Main-CI](https://github.com/ichrob/gold-dashboard1/actions/runs/48363133545) bestand mit 5.846 Python-/PostgreSQL-Tests ohne Skips, 14 R2-Budgettests, 31 Journal-/Restore-/Delta-Tests und 20 Worker-Referenzübergängen. Der exakte PR-Stand bestand außerdem die Kotlin-/APK-Prüfung, 53 Emulator-Gerätetests und den gesonderten Advanced-Security-Ergebnischeck. Eine echte Samsung-Bedienabnahme ist damit nicht ersetzt.

Der Adapter ergänzt ausschließlich lesende Katalogeinträge: vorhandene Verbindungs-, Text- und Fensterzugriffsmerkmale des Produktlesers, getrennte Startmerkmale der Goldsuche und des Detaillaufs, das tatsächlich gespeicherte Anforderungsbudget sowie die festen Höchstbudgets. Die Budgetwerte stammen unmittelbar aus denselben Konstanten wie die Laufzeit; ihre Werte und die bestehenden Schutzregeln bleiben unverändert. Ein gespeichertes Budget oder Startmerkmal wird nicht als Beleg eines noch laufenden oder erfolgreich abgeschlossenen Auftrags ausgegeben. Das Öffnen des Katalogs prüft keine Frist mit Seiteneffekt, verbraucht keine Versuche und löst keinen Abbruch aus.

Die Anzeige übernimmt außerdem den letzten Goldsuchgrund aus dem Speicher und den letzten gespeicherten Detailgrund getrennt mit ihren jeweiligen **Originalereigniszeiten**. Vom gespeicherten Detailereignis gelangen nur `code` und `at` in den Katalog; ein möglicherweise früherer Lauf wird als solcher kenntlich gemacht. Fehlende oder ungültige Zeiten bleiben unbekannt. Ein allgemeines `PROTECTED_VIEW` erhält keine erfundene Unterursache. Ein neuer ausdrücklicher Bedienknopf öffnet den vorhandenen Einlesebericht mit Ursachen und Originalzeiten; Produktkennungen, Kurse, Screenshots, PINs und rohe Bildschirmtexte werden dem Katalog nicht hinzugefügt.

Die zwölf gezielten Python-Quell-/Navigationsprüfungen bestanden auch im unabhängigen Review. Die fünf neuen Kotlin-Testmethoden sind im erfolgreichen JVM-Lauf enthalten. Es entstanden kein neuer veränderbarer Schalter, keine zusätzliche Freigabe, kein Speicher- oder Netzwerkpfad und keine neue Sperr- oder Orderpolitik.

**Serverproduktprüfung abgeschlossen:** [PR #2619](https://github.com/ichrob/gold-dashboard1/pull/2619) liefert die datierte anonyme Projektion mit echten Zeitgrenzen und den vorhandenen Gründen fehlender Nachweise. Sie nutzt die bestehende authentifizierte Diagnosebestätigung und regulär gelesene Quellen. Der [Vertrag v1](owner-product-evidence-v1.md) erhält Originalzeiten und bindet die Projektion an die exakte ursprüngliche Produktliste. Vollständige PR-/Main-CI, signierte Veröffentlichung und die oben datierte echte Laufzeitprüfung sind abgeschlossen. Die beobachteten zehn Produkte und vier `terminated`-Gründe sind keine Handelsfreigabe. [Vollständiger Teilabschluss](https://github.com/ichrob/gold-dashboard1/issues/2216#issuecomment-7562691758).

**Anschließend vorbereiteter Teilumfang:** Die vorhandene authentifizierte Cloudflare-Statusantwort erhält einen kleinen Konfigurationsbeleg für ihren tatsächlichen Dispatcher. [Vertrag und Grenzen](owner-cloudflare-config-v1.md) trennen diese Beobachtung ausdrücklich von ausgeführten Classic-Ticks, Ledgerständen und Originalkursen. Der bestehende Leseweg, ein begrenzter Prozesscache und die normale Diagnosequittung verbinden den Beleg ohne weitere SQL-Abfrage oder Zeitsteuerung. Diese nächste Änderung ist erst mit eigener vollständiger CI, signierter APK, tatsächlichem Worker-/Serverrollout und datiertem Liveabruf produktiv abgenommen.

**Für #2216 weiterhin offen:** die übrige tatsächlich belegte Cloudflare-Modulabdeckung sowie die **Samsung-Abnahme** von Menü, Bericht/Kopieren und bestehendem Anwenden-/Rücksetzen-Ablauf. Ein Konfigurationsbeleg ersetzt keine ausgeführte Simulation. #2216 bleibt offen; die ursprüngliche Abschlussbedingung in der folgenden 39er-Tabelle bleibt erhalten.

## #1206: Detailquittungen an das gesendete Original binden

Die weitere Codeprüfung fand konvertierende Wahrheits-/Zahlabfragen an Detail-ACKs sowie eine fehlende Bindung des verspäteten ACK-Commits an die ursprüngliche Kopplung und den tatsächlich gesendeten Originaltext. Der vorbereitete enge Fix verlangt echte Booleans, eine exakt passende Batch-ID und ganzzahlige Revision, reserviert dieselbe Kopplung für Status und Upload und prüft sie beim lokalen Commit erneut. Schlüssel und Originaltext bleiben bis zum Commit gebunden; ein gleicher neuer Batch-/Revisionswert genügt nicht. Für laufende Streams muss auch das ursprüngliche Laufobjekt samt Snapshot noch übereinstimmen.

Die gezielten lokalen Prüfungen und der unabhängige Review sind abgeschlossen; die tatsächlichen Android-Parser- und Commitfälle sind im bestehenden Emulator-Runner verdrahtet. Vollständige Kotlin-/Android-CI und signierte Auslieferung bleiben eigene Gates dieses Folgestands. Diese Integritätsfehler sind **keine nachgewiesene Ursache der 22 alten DEFERRED-Details**. Deren fehlende ursprüngliche Listenbelege und die archivierten technischen Quittungen bleiben getrennt zu lösen.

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

Die folgende ursprüngliche Zuordnung wurde anhand der Originalfundstellen und des Codes auf Main `3b5f14f50c0b4ed05ae8c30367e1fd35a9b9df39` geprüft. Die Korrekturen sind inzwischen im oben belegten Servermain enthalten; der aktuelle CodeQL-Ergebnisstand beträgt 41 offene Meldungen mit der oben ausgewiesenen Zusammensetzung. Es wurden keine Regeln deaktiviert, Warnungen im Code unterdrückt oder GitHub-Befunde pauschal verworfen.

### Konkrete Korrekturen

- **#49, #69, #70:** Feste zulässige OAuth-/Kerzen-/H1-Archivpfade werden unmittelbar vor dem Netzwerkaufruf ausgewählt. Die bisherigen festen Origins und Redirect-Sperren bleiben bestehen.
- **#51:** Der eigentliche Anhangabruf kontrolliert die Zieladresse. API-Zugangsdaten sind ausschließlich am exakten autorisierten Postfach-/Anhangsendpunkt zulässig. Signierte Download-URLs behalten ihre Bytes; DNS wird einmal aufgelöst, nicht öffentliche Adressen werden verworfen, der Socket wird an diese geprüfte Adresse gebunden. Standard-TLS mit dem ursprünglichen Hostnamen bleibt aktiv; Redirects und Proxytunnel werden abgelehnt.
- **#60:** Unsichtbarer Kommentar-/Script-/Style-Text konnte eine fehlende JSON-Einheit fälschlich ersetzen. Ein Standard-HTMLParser und nachgestellte Originalfehlerfälle sichern die sichtbare Feinunzen-Angabe. Identität, Originalzeit und fachliche Kursfreigaben bleiben unverändert.
- **#2, #3:** Dynamische Trade-Hinweise werden mit Textknoten dargestellt. Markup in einer Währungsanzeige oder Warnung wird nicht mehr als HTML interpretiert. Zwei angrenzende dynamische Stop-Hinweise nutzen denselben Pfad.
- **#47, #48:** Steuerzeichen in Antwort-Headern bzw. reflektierter Origin werden vor der Ausgabe abgelehnt. Beide statischen Meldungen sind weiterhin offen. Der unabhängige Storage-Review bestätigte mit 396 + 198 Grenzprüfungen, dass die geprüften Headerguards keinen Bypass zulassen; dies ist ein begrenzter Befund zu diesen konkreten Ausgabepfaden, keine pauschale Sicherheitsfreigabe.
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

### Zwei zusätzliche Testfixture-Meldungen

Die neuen Meldungen **#73/#74** betreffen Testfixtures. Der unabhängige Storage-Review prüfte ihren Kontext; **acht zugehörige Testfixture-Tests bestanden**. Sie bleiben im tatsächlichen Zähler der offenen Meldungen enthalten. Zusammen mit den 37 ursprünglichen Kontextmeldungen und den beiden geprüften Headerguards ergibt dies **41 offene Alerts**; keiner davon wurde zur Verringerung der Zahl unterdrückt oder verworfen.
