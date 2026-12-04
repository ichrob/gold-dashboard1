# Bob Entwickler · Externe Betriebsdaten

Stand 30. November 2026. Der produktive Speicher ist D1. Der isolierte Turso-Worker verarbeitet dieselben Operations-, Ledger- und Statusanfragen wie der vorhandene Worker. Er benötigt eine eigene Free-Testdatenbank und ein eigenes WRITE_TOKEN. Es gibt keine Verbindung zu Render. In der Testdatenbank die drei benachbarten Dateien operations-schema.sql, ledger-schema.sql und status-schema.sql anwenden. TURSO_DATABASE_URL und TURSO_AUTH_TOKEN als private Bindings konfigurieren. staging.mjs ist der Einstiegspunkt, ohne Cron. Der Worker verarbeitet ausschließlich die drei unterstützten Pfade.

Lokal: npm ci und node --test staging.test.mjs. Der Test verwendet echtes lokales libSQL und prüft Originalnachweise, Wiederholung, Status und atomaren Rollback. Er misst keine Netzwerkverfügbarkeit.

## Nachweis vor Umschaltung

D1-Zwischenstand am 30. November: 83.663 geschriebene Zeilen, davon 83.624 im Forschungskatalog. Von 14 bis 15 Uhr UTC: 5.088 Writes. Die abgefragten Pläne verwenden den zusammengesetzten Code-Schlüssel, bob_operations_sample, bob_operations_age und bob_status_views_recent. Diese vier Indizes unterstützen produktive Abfragen.

Ein konsistenter Export muss mindestens die vier Tabellen bob_operations_v1, bob_operation_codes_v1, bob_repairs_v1 und bob_status_views_v1 enthalten. B2-Free-Kapazität einschließlich alter Objektversionen und Kostenlimits kontoweit prüfen. Privaten Bucket und darauf beschränkten Schlüssel verwenden. verify_archive.py benötigt boto3, B2_ENDPOINT, B2_REGION, B2_KEY_ID und B2_APPLICATION_KEY. Aufruf: python verify_archive.py snapshot.sql --bucket BUCKET. Es sichert komprimiert und prüft SHA-256, Tabellenzahlen, SQLite-Integrität und Fremdschlüssel nach erneutem Download. Wiederholungen seriell ausführen.

Produktivfreigabe offen: Konto und Kapazität beider Ziele, echter Backup-Restore, Import, Abgleich aller Zeilen und zwischenzeitlichen Änderungen, Fehler-/Latenzmessung und Rücksynchronisierung für den Rückweg. Schreibende und lesende Aufrufer der drei Pfade gemeinsam umstellen. Tatsächliche Writes pro voller Marktstunde und UTC-Tag sowie Zielreserven anschließend prüfen. Stilllegung der D1-Kopie erst nach bestätigter Abnahme.

## Live-Prüfung vom 30. November 2026

Im Konto ichrob (Free) ist bob-operations-staging in Frankfurt eingerichtet. Der SQL-Katalog meldet vier Bob-Tabellen und acht benannte Indizes. Ein synthetischer Diagnoseeintrag wurde über die Turso-Konsole geschrieben und in einer getrennten Abfrage genau einmal mit Zustand ok gelesen. Der Einzeltest belegt die SQL-Anbindung über die Konsole. Worker-Zugriff, Lastmessung, B2-Restore echter Daten und produktive Umschaltung stehen aus.

## Backblaze B2 · 30. November 2026

Privater, verschlüsselter Bucket `ichrob-bob-operations-archive` in `eu-central-003`. Der Konto-Bereich Caps & Alerts zeigt 0 USD für 10 GB Speicher sowie 0 USD für 1 GB Download am Tag und je 2.500 Klasse-B-/C-Transaktionen pro Tag. Bei Einrichtung 0 Dateien und 0 Bytes. Der Zugriff vom Sicherungsprogramm und der Restore aus diesem Bucket sind offen.

## B2-Wiederherstellungsnachweis vom 30. November 2026

Ein konsistenter D1-Export der vier Betriebstabellen wurde komprimiert und im privaten EU-Bucket gespeichert (AES256/SSE-B2). Das erneut von B2 heruntergeladene Objekt ergab nach Dekomprimierung denselben SHA-256 wie das Original: 1d8d6296c59f2c6f3ad4dcf9146dc721f9d5fd8d7fb977fba7395826484b5930. Archivgröße 766.804 Bytes bei 8.515.500 Bytes SQL. SQLite-Integrität und Fremdschlüssel geprüft. Restore: 5.539 Betriebsereignisse, 16.470 zugehörige Code-Nachweise, 124 Reparaturzeilen und 23 Statuszeilen. Dieser manuelle Ende-zu-Ende-Test deckt die Bestandsdaten zum Exportzeitpunkt ab. Automatische Sicherung, laufende Replikation und Umschaltung sind separat abzunehmen.

## Folgesicherung und Importstatus

Der bestehende Speicherwächter enthält jetzt die B2-Folgesicherung im 04:15-Uhr-Lauf (Europe/Zurich). Er vergleicht den SHA-256-Dateinamen vor dem Upload und prüft bei neuen Archiven die zurückgeladene Datei per Restore, Fremdschlüsseln und Tabellenzahlen. Der erste unbeaufsichtigte Lauf ist noch zu belegen. Der an Turso übergebene SQLite-Import mit 22.156 Datensätzen wurde nach erneuter Prüfung nicht als neue Datenbank angezeigt. Das bisherige Staging enthält nur Testdaten. Keine Produktivumschaltung. D1-Zwischenstand aus GraphQL: 93.254/100.000 Schreibzeilen und 2.280.490/5.000.000 Lesezeilen am 30.11.2026. Die sechs untersuchten Prüf-/Forschungs-Worker haben keine eigenen Cron-Einträge. Aufrufe durch andere Dienste sind damit nicht ausgeschlossen.

## D1-Sparbetrieb für gleichartige Health-Nachweise

Der produktive Writer erhält weiterhin jede Meldung und ihren ursprünglichen Zeitpunkt. Im Modus HEALTH_CODE_STORAGE=compact speichert er die sortierte Kombination von Good-/Bad-Codes als gemeinsames Muster. Je Ereignis bleibt ein separat zuordenbarer Nachweis bestehen. Der Report liest beide Speicherformate, wertet die strikte Untergrenze observed > after aus und behält Legacy-Evidenzversionen bei. Alle drei Schreibschritte erfolgen in derselben D1-Transaktion. Beim Archivieren entfernt der Fremdschlüssel die zugehörige kompakte Beobachtung. Der Sicherungsumfang enthält zusätzlich bob_health_samples_v2 und bob_health_flags_v2; neue Archive mit --require-compact prüfen.

Rückrollziel für **neue** Schreibvorgänge: Worker-Version b01b225f-c753-49dc-863c-444b9786989e (Dual-Reader, Legacy-Writer). Diese Version kann bereits gespeicherte kompakte Beobachtungen lesen. Die historische Version 72ae5fbc ist nach Beginn kompakter Writes als Rückrollziel ungeeignet. Kompakter Writer: a3d6af80-92cb-469b-ad6e-557664803812. Die Tabellenerweiterung ist additiv. Keine Altbestände umschreiben. Bei frischer Installation operations-schema.sql vor dem Worker anwenden.

Lokales Replay aus verifiziertem B2-Archiv: 2.911 echte Health-Ereignisse, 54 Ergebnisvergleiche über neun Codes und sechs Zeitgrenzen exakt gleich, einschließlich first/last. Früher 16.470 Codezeilen, jetzt 2.904 Nachweiszeilen und 79 Musterzuordnungen. Dies sind logische Datenmengen, keine hochgerechneten Cloudflare-Abrechnungswerte.

Der Live-Sortierindex für Statusansichten erfasst nur key!='default'. Direkte Statusabfragen nutzen den Primärschlüssel. Der ursprüngliche Index lässt sich per CREATE INDEX bob_status_views_recent ON bob_status_views_v1(name,at DESC) wiederherstellen. Der erste reguläre Messpunkt nach der Änderung (17:46 UTC) ergab zwei geschriebene Zeilen für zwei Status-UPSERTs.

## Nativer Abschnittsimport und Archivcursor

`native-import.mjs` verarbeitet einen abgeschlossenen JSON-Abschnitt mit genau
den sechs Journaltabellen. Je Tabelle enthält das Objekt Positionszeilen in der
Spaltenreihenfolge des jeweiligen CREATE TABLE. Für Samples lautet die Reihenfolge
flags, observed, event_id. Leere Tabellen müssen als leere Arrays erscheinen.
Höchstens 256 Zeilen und 4 MiB je Abschnitt. Ein Ereignis, seine gesamte Evidenz
und das verwendete Flags-Dictionary gehören in denselben Abschnitt. Eine
Dictionary-Zeile darf in mehreren Abschnitten identisch vorkommen. Den SHA-256
der exakten UTF-8-Bytes aus einem unabhängig aufbewahrten, vertrauenswürdigen
Quellmanifest entnehmen. Der Aufruf mit dem Journal-Ziel in TURSO_DATABASE_URL
und dem zugehörigen TURSO_AUTH_TOKEN lautet
`node native-import.mjs abgeschlossener-abschnitt.json SHA256`.
Eine Abweichung bei einem bestehenden Schlüssel (auch bei Statusansichten)
verwirft die Transaktion. Einen neuen Quellschnitt für veränderliche Zeilen
gesondert abstimmen. Das Programm bestätigt die importierten Abschnitte. Die
Abdeckung sämtlicher Quellzeilen und zwischenzeitlicher Änderungen muss über
das übergeordnete Quellmanifest belegt werden.

Für optionale Archivierung im isolierten Worker ein eigenes OPS_ARCHIVE binden.
Zusätzlich operations-archive-cursor.sql anwenden. Bei Migration den
abgenommenen Quellcursor und seine Generation separat übernehmen. Der
Worker hält den Client nach dem Schreib-ACK bis zum Archivabschluss offen.
Die Nutzerfreigabe für die produktive Umschaltung setzt die dokumentierten
Kapazitäts-, Remote-Restore-, ACK-, Leser- und Inflight-Nachweise voraus.

Ein unabhängiger B2-Readback erfolgt mit
`python verify_archive.py --bucket BUCKET --restore-sha256 SHA256 --source-bytes BYTES`.
Beide Werte stammen aus dem abgeschlossenen Quellmanifest. Der Aufruf benötigt
ausschließlich das vorhandene B2-Objekt und Leserechte. Er prüft AES256,
Originalgröße, SHA-256 und die Wiederherstellung aller sechs Tabellen in einer
frischen lokalen Datenbank.

Das vorhandene Ziel in bob-operations-staging trägt das Präfix bob_next_.
Die ersten fünf Tabellen und ihre Fremdschlüssel wurden am 03.12. direkt am
Ziel geprüft. Die sechste isolierte Tabelle wird additiv mit
native-journal-staging.sql angelegt. Vor jedem Import werden Spalten,
Typen, Primärschlüssel und die Referenzen der Evidenz geprüft. Der Import
schreibt ausschließlich in diese sechs isolierten Tabellen. Der bestehende
Produktivpfad für Statusansichten verwendet bob_current_status_v2.

Für die Abnahme des nativen Bestands im Staging-Adapter
`JOURNAL_TABLE_SET=next` setzen. Er greift dann für Operations, Ledger,
Status-v1 und Archivcursor auf die isolierten Tabellen zu. SQL-Werte werden
unverändert als Parameter übergeben. Die additive Migration legt den getrennten Archivcursor zunächst leer an.
Erst den belegten Quellcursor übernehmen und danach das Archiv-Binding aktivieren.
