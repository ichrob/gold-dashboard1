# Bob Entwickler — Basisversion

Eigenständige, mobil bedienbare lokale Web-App. Kein Eingriff in Bob Handy oder Produktionsserver.

## Aktuelle Auslieferung

Änderungen unter `bob-entwickler/` werden im bestehenden Android-Workflow geprüft. Ein PR baut die Debug-App und eine unsignierte stabile Variante; er erhält keinen privaten Signierschlüssel. Nach erfolgreicher Bob-CI auf dem exakten aktuellen Main-Commit erstellt ein eigener Entwicklerjob im bereits vorhandenen vertrauenswürdigen Android-Releaseworkflow die dauerhaft signierte Variante. Auch Änderungen der Python-Konsole werden berücksichtigt. Der Handy-Build hat weiterhin seine eigene unveränderte Änderungserkennung.

Die stabile App heißt `ch.bob.entwickler.stable`, verwendet eine eigene steigende Versionsreihe ab `20000 + Workflow-Laufnummer` und wird unter `bob-entwickler-stable-v<Versionscode>` mit `Bob-Entwickler.apk` veröffentlicht. Die ursprüngliche Debug-App `ch.bob.entwickler` und ihre Daten bleiben getrennt erhalten. Sie muss nicht deinstalliert werden. Eine Datenübernahme über vorhandene Teilen-/Export-/Import-Funktionen erfordert weiterhin eine ausdrückliche lokale Handlung und einen Gerätetest. Ein veröffentlichter Download ist kein Installations- oder Migrationsnachweis.

`Bob-Entwickler-KI-Zentrale.zip` enthält die sechs fest ausgewählten Konsolendateien einschließlich `activity.py` aus genau demselben Commit. Ältere Veröffentlichungen mit fünf Dateien werden weiterhin gegen ihren eigenen Quellcommit geprüft. `BUILD.json` nennt Quellrevision, Größen und SHA-256 von ZIP und APK. Bei der stabilen Variante enthält es außerdem die tatsächlich geprüfte Paketkennung, Version und den öffentlichen Zertifikatsfingerabdruck. `SHA256SUMS.txt` bindet zusätzlich das Manifest. Lokale Datenbanken, Tokens und uncommittete Dateien werden nicht verpackt. Vorhandene Veröffentlichungen werden nicht ersetzt; beim Nachlesen werden tatsächliche Dateien, Git-Inhalte und bei stabilen APKs auch die Signatur und das kompilierte Manifest erneut geprüft.

Auch wenn Main später nur Serveränderungen enthält, wird ein vorhandenes Entwicklerpaket wirklich nachgelesen. In diesem Prüfpfad werden die veröffentlichte Version und ihr eigener Tag-Commit verwendet. Der aktuelle vertrauenswürdige Prüfer vergleicht die ZIP mit diesen älteren Git-Objekten in einem separaten Arbeitsverzeichnis; älterer Programmcode wird dabei nicht ausgeführt. Dieser Pfad benötigt nur den öffentlichen Zertifikatsfingerabdruck und die SDK-Prüfwerkzeuge: kein Gradle-Build, kein privater Signierschlüssel, kein Ersatz vorhandener Assets und kein neuer Versionscode.

Die bestehende, bereits für Bob Handy und Bob Zentrale verwendete Signatur bleibt ausschließlich im vertrauenswürdigen Main-Job. Die Entwickler-App verwendet keine gemeinsame Android-UID, keine Android-Berechtigungen, keine Instrumentation und keine weiteren exportierten Komponenten außer ihrer Startansicht. Diese Grenzen werden im fertigen APK geprüft, nicht nur im Quellmanifest. Ein gemeinsames Zertifikat allein ersetzt diese Trennung nicht; spätere zusätzliche Komponenten oder Rechte werden vom Releasecheck abgewiesen. Es wird kein neuer Schlüssel oder Account benötigt.

Stabile Entwickler-Releases setzen ausdrücklich nicht den globalen neuesten Bob-Handy-Download. Die getrennten Debug-Pakete unter `bob-entwickler-<vollständiger Commit-SHA>` bleiben Testversionen. Die nachfolgenden Versionsabschnitte beschreiben die historische Entwicklung und ältere Downloads; ob ein neuer Stand tatsächlich verfügbar ist, belegen erst die erfolgreiche Main-Pipeline und die nachgelesenen Release-Assets. Die Konsole kann nach dem Entpacken wie unten beschrieben gestartet werden.

## Start (Python 3.10+, keine zusätzlichen Pakete)
In einer lokalen Python-Umgebung, auch Termux möglich:
```sh
cd bob-entwickler
python app.py
```
Im Browser http://127.0.0.1:8765 öffnen. Nur Loopback; nicht öffentlich freigeben.
Für GitHub-Aufträge BOB_GITHUB_TOKEN als Umgebungsvariable im lokalen Prozess einrichten (auf dieses Repository begrenzt, Issues read/write und Contents read). Niemals einen Token ins Repository oder in einen Auftrag schreiben. Das Repository ist öffentlich. Für vertrauliche Aufträge später eine private Warteschlange nutzen.

Optional: lokaler Ollama-Dienst auf 127.0.0.1:11434 und installiertes Modell; BOB_LOCAL_MODEL auf dessen Namen setzen. Modell ist nicht enthalten. Die Anwendung erzeugt einen Plan, führt keine Modellbefehle aus. KI-Betrieb auf Samsung ist nicht verifiziert.

Tests: `python -m unittest discover -s bob-entwickler -v` (aus Repository-Wurzel).

## Offene Aufgaben im gesamten Repository

Die lokale Konsole lädt auf „Jetzt abrufen“ die offenen GitHub-Issues und Pull Requests von Bob. Beide Listen sind getrennt, auch Aufgaben ohne Titelpräfix erscheinen. Der Abruf umfasst bis zu drei Seiten zu je 100 Einträgen. Bei erreichter Grenze erscheint ein Teilhinweis, bei einem Abruffehler eine Fehlermeldung. Die GitHub-Links öffnen die vollständigen Listen, auch direkt aus der Android-App. Der bisherige Verlauf der mit Bob Entwickler erfassten Aufträge bleibt separat. Der Abruf startet keine Reparatur und benötigt keinen laufenden Wächter.

## Lokaler Auftragsverlauf und Wartung

Die lokale Python-Konsole speichert ihre Aufträge und Antworten auf dem Handy. Unter „Auftragsverlauf“ lädt „Verlauf aktualisieren“ die gespeicherten Einträge; „Ansehen“ öffnet einen einzelnen Auftrag und seine gespeicherte Antwort auch nach einem Neuladen der Seite. Die Zustände lauten „begonnen“, „Antwort gespeichert“ und „fehlgeschlagen“. „Begonnen“ belegt nur den gespeicherten Start: Nach einem Abbruch kann der Abschluss fehlen, ohne dass noch ein Prozess arbeitet. „Antwort gespeichert“ ist kein Beleg für eine ausgeführte Codeänderung oder eine produktive Auslieferung. Der Verlauf erfasst Aufträge ab dieser Konsolenversion; frühere, nicht gespeicherte Antworten werden nicht rekonstruiert.

Lokal werden höchstens 100 Aufrufe gespeichert; die Oberfläche zeigt die letzten 20. Bei neuen Aufträgen werden bei Bedarf die ältesten abgeschlossenen Einträge entfernt. Offene Startbelege bleiben erhalten.

Für die Wartung stehen im Konsolenordner zwei lesende Befehle bereit:

```sh
python activity.py --limit 5
python activity.py --id HEX
```

Die erste Abfrage liefert ausschließlich Statusmetadaten, keine Auftragstexte oder Antworten. `HEX` wird durch die ID eines Eintrags ersetzt; die Einzelabfrage liefert dessen begrenzten, bereinigten Inhalt. Jede JSON-Ausgabe ist auf 7000 Byte begrenzt. Die CLI liest nur eine vorhandene lokale SQLite-Datenbank und legt bei fehlenden Daten keine an. Die strikte Diagnose verweigert Datenbanken im WAL-Modus oder mit WAL-/SHM-Begleitdateien, damit auch beim Lesen keine Dateien angelegt oder verändert werden. Die Daten sind lokal und unverschlüsselt; bekannte sensible Angaben werden für die Ausgabe bereinigt, eine vollständige Erkennung beliebiger Geheimnisse in Freitext ist damit nicht zugesichert. Keine Zugangsdaten in Aufträge schreiben.

Der bestehende, auf zwei Stunden begrenzte Wartungszugang bleibt erforderlich, damit ein berechtigter Helfer diesen Verlauf auf dem Handy lesen kann. Die Funktion richtet keine permanente Fernverbindung, Chrome- oder Vollhandyfreigabe und keine Cloud-Synchronisation ein. Sie benötigt keine zusätzlichen Dienste und verursacht keine zusätzliche Renderlast oder Dienstkosten. Die installierte Android-App muss für diese Konsolenfunktion nicht ersetzt werden; die Python-Konsole und ihre lokale Datenbank bleiben getrennte Bestandteile. Der tatsächlich installierte Stand und die Anzeige auf dem Handy sind gesondert zu prüfen.

## Funktionsumfang / Abnahme
- [x] Einfache deutschsprachige mobile Oberfläche, Texteingabe.
- [x] GitHub-Issue-Erfassung mit Offenlegungshinweis, Auftragsliste, Links zu PRs, Builds, Releases.
- [x] Optional lokaler KI-Plan mit explizit gewählter Quelldatei.
- [x] Lokale Sitzung, kein Token im Browser, keine Produktionsänderung.
- [x] Native Android-App (Debug-Build erfolgreich; Gerätetest offen).
- [ ] Sprache und Screenshot-Eingabe.
- [ ] Automatisierte Quellcodeanalyse, isolierter Agent, kontrollierte Branch-/PR-Erstellung, Tests und Reparaturschleife.
- [ ] Authentifizierter privater Auftragsserver, dauerhafte Queue, Wiederanlauf, Konfliktkoordination mit bestehenden Bob-Wächtern.
- [ ] Regelregister und Versions-/Rollback-Funktion; Transaktionslogik in einer isolierten Testumgebung; keine Umgehung externer Authentifizierung oder unbestätigte Echtgeldorders.
- [ ] Render, Cloudflare, Oracle, Datenbank, Drive, Bob-Dienste mit getrennten minimalen Rechten; SnapTrade nur lesen.
- [ ] Release-Pipeline, verifizierte APK, Downloadstatus, Push, Kostenwächter (keine kostenpflichtigen Dienste ohne Zustimmung).

Ein erfasstes Issue bedeutet nicht, dass ein Agent gestartet wurde. Ein geschlossener Auftrag ist kein Release-Nachweis. Für reale Ausführung fehlen Agent, Infrastruktur und Abnahmetests.

## Android-Testversion 0.1.0
Der separate Workflow Bob Entwickler Android APK erstellt ein signaturgeprüftes Debug-Artefakt samt SHA256. Erfolgreicher Build vom 28.11.2026: https://github.com/ichrob/gold-dashboard1/actions/runs/46118748665 . Die App speichert Aufträge lokal und übergibt sie auf Wunsch per Android-Teilen oder an die lokale Web-Konsole. Sie enthält keinen eigenen KI-Server. Ein Gerätetest und eine dauerhaft signierte Release-APK stehen noch aus.

## Automatische Dateisuche und Codevorschlag
Die Web-Konsole sucht anhand deutscher Schlüsselwörter passende Pfade im GitHub-Baum (maximal 15 Kandidaten), lädt begrenzten Quelltext und erzeugt mit einem eingerichteten lokalen Modell einen Plan. Für eine ausgewählte Quelldatei kann sie einen strukturierten Änderungsvorschlag mit Unified Diff, SHA256 des Ausgangstexts, Testvorschlägen und ggf. Python-Syntaxprüfung erstellen. Der Vorschlag wird nicht ausgeführt oder automatisch veröffentlicht. Es fehlen weiterhin die isolierte Anwendung, vollständige Funktionsprüfung, Branch-/PR-Erstellung und die automatisierte Reparaturschleife. Modellantworten müssen fachlich geprüft werden; Syntaxprüfung bedeutet keine Sicherheits- oder Funktionsprüfung.

## Lokale Entwurfsverwaltung
Neue Codevorschläge werden in einer lokalen SQLite-Datenbank mit Originaltext, SHA-256, Änderungsvorschlag und Zeitstempel gespeichert. Die Oberfläche zeigt gespeicherte Entwürfe, prüft die aktuelle Quellversion und ermöglicht Archivierung sowie Wiederherstellung. Standardpfad: ~/.bob-entwickler/drafts.sqlite3 (alternativ BOB_DEV_STATE). Die Datenbank ist nicht verschlüsselt; sie ist lokal und unter POSIX auf Dateirechte 0600 beschränkt. Maximal 200 Entwürfe; bei Erreichen der Grenze wird kein bestehender Entwurf automatisch gelöscht. Keine Änderungen am Repository oder Produktionscode durch diese Funktion. Die Wiederherstellung betrifft Entwürfe, nicht bereits veröffentlichte Softwareversionen.

## Dauerhafter Download der Testversion
Die Android-CI erstellt zusätzlich zu den zeitlich begrenzten Buildartefakten eine eigenständige GitHub-Vorabveröffentlichung mit dem Tag bob-entwickler-v0.1.0-test, der APK und SHA256SUMS.txt. Nur der explizite Bob-Entwickler-Entwicklungszweig dieses Repositories darf die erste Testveröffentlichung auslösen; vorhandene Releases werden nicht überschrieben und Bob-Handy-Releases bleiben unverändert. Die separate Veröffentlichung bleibt bestehen, solange sie nicht gelöscht wird. Die tatsächliche Veröffentlichung ist anhand der Release-Assets zu prüfen. Es handelt sich um eine Debug-APK, nicht um eine dauerhaft signierte Produktionsversion. Wegen möglicherweise wechselnder Debug-Signaturen können spätere Updates eine Migration der lokal gespeicherten Aufträge und eine Neuinstallation erfordern. Eine stabile Release-Signatur und ein Gerätetest bleiben Voraussetzungen für eine reguläre Update-Pipeline.

## Ein-Knopf-Auftrag (lokale Web-Konsole)
Auftrag eingeben und „Auftrag starten (lokaler Entwurf)“ wählen. Bei einem eindeutigen Dateikandidaten erstellt das konfigurierte lokale Modell unmittelbar einen gespeicherten Codeentwurf mit Diff, Original und Prüfsumme. Bei uneindeutigen oder unvollständigen Suchergebnissen wird eine Dateiauswahl angeboten, ohne eine Änderung vorzunehmen. Die Pfadsuche ist heuristisch, keine semantische Vollanalyse. Der Entwurf ist kein ausgeführter Auftrag, kein PR und kein Release. Native Android-App und lokale KI-Konsole sind noch getrennte Komponenten.

Dauerhafte Testveröffentlichung vom 28.11.2026: https://github.com/ichrob/gold-dashboard1/releases/tag/bob-entwickler-v0.1.0-test . Der Veröffentlichungsjob hat Prüfsumme und vorhandene Assets erfolgreich geprüft. Die Testversion verwendet eine Debug-Signatur; ein Geräte- und Update-Test steht aus.

## Geprüfte Dokumentations-PRs
Die lokale Web-Konsole kann einen gespeicherten, nicht archivierten Dokumentationsentwurf nach konkreter Vorschau und Bestätigung seiner öffentlichen Veröffentlichung als eigenen GitHub-Entwurfs-PR anlegen. Der Schreibumfang ist auf README.md sowie Markdown-Dateien unter docs/ und bob-entwickler/ beschränkt; ausführbarer Code, Authentifizierung, Transaktionslogik und CI-Dateien sind nicht freigegeben. Die Quellversion wird an einem unveränderlichen Commit geprüft. Der Branch ist je Entwurf eindeutig und wird nur neu angelegt, nie überschrieben. Ein bestehender PR wird wiederverwendet. Keine automatische Zusammenführung oder Ausführung. Für diese Funktion sind zusätzlich Contents write und Pull requests write am begrenzten GitHub-Token nötig; keine Admin-Rechte. Nur nach Bedarf aktivieren. GitHub-Integration bislang mit Mock-Tests, echter Ende-zu-Ende-Test mit konfiguriertem Token noch offen. CI ist gesondert am erzeugten PR zu prüfen.

## Android → lokale KI-Zentrale
„Auftrag starten“ speichert den Auftrag in der Android-App und öffnet die lokale Konsole unter http://127.0.0.1:8765/ mit vorausgefülltem Text. Bestehende Aufträge können ebenfalls erneut geöffnet werden. Die Übergabe verwendet den URL-Fragmentteil (kein Auftrag im HTTP-Request), den die Konsole nach dem Einlesen entfernt. Der lokale Browser kann die aufgerufene Adresse dennoch vorübergehend verarbeiten; keine Zugangsdaten in Aufträge schreiben. Die Konsole startet den Entwurf erst nach bewusstem Klick. Falls die lokale Python-/KI-Umgebung nicht läuft, bleibt der Auftrag auf dem Handy erhalten. Test der tatsächlichen Browser-Importfunktion per Node-VM; Android-Gerätetest noch offen. Der veröffentlichte Download 0.1.0 ist der frühere geprüfte Stand und wird nicht überschrieben. Eine neue APK und eine stabile Update-Signatur müssen separat verifiziert werden.

## Fehlerzentrale und Bereitschaft
„Verbindungen prüfen“ kontrolliert den lesenden GitHub-Zugriff, die lokale Ollama-Modellliste und die Verfügbarkeit des lokalen Entwurfsarchivs. Fehlende Konfigurationen und Dienste werden getrennt gemeldet. Die Netzwerkprüfungen verwenden jeweils ein 8-Sekunden-Timeout; Zugangsdaten und rohe Fehlertexte werden nicht angezeigt. Es werden keine Aufträge veröffentlicht. Ein grüner Status ist kein Nachweis für funktionierende KI-Inferenz, GitHub-Schreibzugriff, Gerätebetrieb oder vollständig autonome Auftragsausführung.

## Version 0.1.1: APK und passende KI-Zentrale
Die neue Veröffentlichung bob-entwickler-v0.1.1-test bündelt eine eigenständige Debug-APK, Bob-Entwickler-0.1.1-KI-Zentrale.zip und SHA256SUMS.txt. Die CI prüft die Android-App und die Python-Tests, bevor die Dateien bereitgestellt werden. Die ZIP enthält ausschließlich die fest ausgewählten Python-Quelldateien und diese Anleitung, keine Tokens, Modelle oder privaten lokalen Datenbanken. Zum Start ZIP entpacken, in den Ordner bob-entwickler wechseln und python app.py ausführen; Ollama und GitHub-Zugang sind weiterhin separat einzurichten. Der Buildstatus und die tatsächlichen Release-Assets müssen geprüft werden, bevor die neue Version als verfügbar gemeldet wird.

Eine Debug-Signatur ist nicht automatisch über verschiedene CI-Builds stabil. Version 0.1.0 bleibt als eigene Veröffentlichung unverändert erhalten. Falls Android ein Update aufgrund unterschiedlicher Signaturen verweigert, nicht ungeprüft deinstallieren: zuerst alle benötigten lokalen Aufträge über die vorhandene Teilen-Funktion sichern. Für eine reguläre Update-Kette ist ein dauerhaft sicher verwahrter, gesondert eingerichteter Signierschlüssel erforderlich. Dieser ist noch nicht eingerichtet; ein Gerätetest bleibt offen.

## Update-Vorbereitung und vereinfachter Einstieg
Die nächste Android-Entwicklungsversion enthält Export und Import der lokalen Auftragsliste über die Android-Dateiauswahl. Die JSON-Sicherung enthält Auftragstexte im Klartext, keine KI-Zentralen-Datenbank; privat aufbewahren. Beim Import werden vorhandene Aufträge nicht ersetzt, gleiche IDs mit abweichenden Daten abgelehnt und keine Aufträge gestartet. Grenze: 200 Aufträge bzw. 2 MiB je Sicherungsdatei. Nicht lesbare lokale Daten werden nicht automatisch überschrieben. Diese Erweiterung ist noch nicht Bestandteil der veröffentlichten APK 0.1.1; Build- und Gerätetest stehen aus.
Die Quellcodesuche im öffentlichen Repository funktioniert nun grundsätzlich ohne GitHub-Token, vorbehaltlich des anonymen API-Limits. Für GitHub-Schreibzugriffe bleibt ein passend eingeschränkter Token erforderlich. Die KI-Zentrale braucht weiterhin ein lokal verfügbares Ollama-Modell. Die veröffentlichte Version 0.1.1 bleibt unverändert: https://github.com/ichrob/gold-dashboard1/releases/tag/bob-entwickler-v0.1.1-test .

## Ziel bearbeiten in der lokalen Konsole

Ein Ziel eintippen oder mit der Tastatur diktieren. Optional einen PNG-Screenshot auswählen. „Ziel bearbeiten“ verknüpft Ziel und erkannten Bildtext. Die Bilderkennung verwendet das lokal installierte Programm Tesseract. Der Screenshot wird ausschließlich über Loopback übertragen. Die lokale Auftragsdatenbank enthält während der Bearbeitung den erkannten Text.

Für RAM und Samsung-Favoriten liest die Konsole vorhandene Fachberichte aus GitHub. Eine Nummer wie #1001 wählt einen Bericht ausdrücklich aus. Kontrollaufträge zeigen den Quellenstand. Untersuchungen verwenden das lokale Ollama-Modell für eine Auswertung mit Befunden und offenen Fragen. Entwicklung und Reparatur erstellen lokale Änderungsentwürfe. Fehlgeschlagene Aufträge bleiben lokal vorgemerkt. Solange die Konsole läuft, versucht sie die Wiederaufnahme mit zunehmendem Abstand von einer bis höchstens dreißig Minuten. Dieselbe Eingabe innerhalb von zehn Minuten liefert nach Abschluss den vorhandenen Bericht. Die Online-Warteschlange besitzt einen eigenen Runner.


## Lokale Entwicklungskoordination und Wiederaufnahme

Die Übersicht „Entwicklungskoordination“ liest Warteschlange und Entwurfsarchiv nur auf Abruf und verlinkt bestehende Fachaufträge. Sie zählt bereite, abklingende und pausierte Aufträge sowie grobe Fehlergruppen; eine gespeicherte Analyse oder ein Entwurf ist kein produktiver Erfolgsnachweis. Die Wiederaufnahme verarbeitet bis zu drei fällige Aufträge pro Durchlauf, älteste Fälligkeit zuerst. Fehlgeschlagene Versuche erhalten lokal persistierte Abstände von 60, 120, 240, 480, 900 und 1800 Sekunden; nach sechs Versuchen bleibt der Auftrag erhalten und wird nicht erneut automatisch versucht. Ein bewusst erneut eingereichter identischer Auftrag kann ihn wieder aufnehmen. Ein wiederhergestellter Bericht enthält eine kompakte Fehlerkategorie und die Zahl der Versuche seit der letzten Freigabe der Wiederaufnahme, keine Rohfehlermeldung. Alte lokale Warteschlangen werden ohne Datenlöschung ergänzt. Es entsteht kein zusätzlicher Wächter, kein Serverdienst und kein Render-Datenbankzugriff. Die Funktion ändert weder produktiven Quellcode noch Handelsrechte.
