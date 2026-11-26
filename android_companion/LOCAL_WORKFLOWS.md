# Meine Aufträge — lokale Bedienabläufe

Implementierter Ausbau, vor signierter Veröffentlichung am Samsung zu prüfen.
In Bob Handy: **Meine Aufträge · Screenshots, Sprache und Abläufe**.
Die separate Android-Bedienungshilfe „Bob · Meine Aufträge“ muss lokal aktiviert
werden. Sie arbeitet nur während eines lokal gestarteten Auftrags in der vom
Nutzer gewählten App. Der bestehende DEGIRO-Leser bleibt separat; DEGIRO wird
nicht durch den allgemeinen Ausführer bedient.

## Ablauf beibringen

1. App wählen, „Bildschirm lernen“ starten, zur gewünschten Ansicht wechseln.
2. Zu Bob zurückkehren und gelernte Beschriftungen anzeigen. Ein Ziel auswählen.
3. TEXT und ERGEBNISTEXT durch konkrete Inhalte ersetzen, weitere Schritte
   ergänzen. Eine Zeile pro Schritt:

   ```text
   Tippe auf "Suche" -> "Suchbegriff"
   Schreibe "Gold" in "Suchbegriff"
   Warte auf "Gold"
   ```

   Diktat versteht auch „Tippe auf Suche und warte auf Suchbegriff“ und
   „Schreibe Gold in Suchbegriff“. Ein Feld kann alternativ über seine angezeigte Android-ID adressiert werden.
4. Unter einem Namen lokal speichern, später laden und einmal starten.
   Kein ChatGPT-Aufruf ist für die Ausführung erforderlich. Über „Gespeicherten
   Auftrag per Sprache starten“ genügt der exakt erkannte gespeicherte Name.

## Grenzen und Erfolgsnachweis

Maximal zwölf Schritte, drei Minuten pro Lauf und zwanzig Sekunden je Schritt.
Ein Klick wird genau einmal angefordert; danach muss ein vorher noch nicht
sichtbarer, ausdrücklich benannter Ergebnistext erscheinen. Schreiben benötigt eine eindeutige Android-Feld-ID und wird am
selben Feld geprüft. Doppelte Ziele, geschützte Ansichten, Appwechsel,
Bildschirmsperre und eigener Touch während der Ausführung stoppen den Lauf.
Es gibt keine Koordinatenklicks, Shellbefehle oder Orderaktionen. Ein Neustart
nimmt nichts wieder auf. STOPP beendet auch die Lesesitzung.

Die Sprachfunktion diktiert Schritte in den Editor; Form und Ziele müssen dem
beschriebenen Wortschatz entsprechen. Das ist **kein universelles Sprachmodell**
und kein beliebiger selbstprogrammierender Agent. Auch gespeicherte Abläufe
werden bei jedem Laden erneut validiert. Sie enthalten Eingabetexte lokal im
privaten App-Speicher; keine Passwörter darin speichern. App-Backups bleiben aus.

## Screenshots und JSON

Direkte Screenshot-Texterkennung in der gewählten App ab Android 11 oder
Bildauswahl über Android (auf maximal 2048 Pixel pro Seite verkleinert). Lokales ML Kit, keine neue Cloud-Verbindung. Es ist
OCR, keine allgemeine visuelle Interpretation von Symbolen oder Diagrammen.
Texte aus Bildern/Dateien werden nur angezeigt und niemals als Befehle behandelt.
Ergebnisse werden nicht in Diagnoseberichte oder Auftragsdateien übernommen.

Die JSON-Suche erhält genau den lokal ausgewählten Ordner über Androids
Dateiauswahl, ohne dauerhafte neue Ordnerfreigabe. Bis zu fünf Unterordnerebenen,
300 Einträge und 50 Treffer, mit Abbruchprüfung nach 15 Sekunden zwischen
Provideraufrufen. Ein blockierender Dokumentanbieter kann länger brauchen.
Lesen bis 1 MiB; Objekt/Array-Validierung; Vorschau bis 20.000 Zeichen. Keine
Änderung, kein Upload und keine Ausführung der Dateiinhalte.

## Abnahme

JVM-Tests: gesamter Plan statt Teil-Ausführung, geschützte/mehrdeutige Ziele,
Klick-Wirkungsnachweis, falsche Eingabefeld-ID, Zeitlimit, Sperre und Appwechsel.
Zusätzlich erforderlich: Android-Build, vorhandene Repository-Gates, signierte
APK und realer Samsung-Lauf einschließlich STOPP, OCR, Dateiauswahl und
abgelehntem Ziel. Quellcode und Lab-APK sind kein Nachweis einer installierten
funktionierenden Erweiterung. Freie KI-Auftragsplanung und visuelle Erkennung
von Symbolen bleiben eine gesonderte, noch nicht implementierte Ausbaustufe.

## Hybrid-Aufträge: lokal ausführen, externe Vorschläge nur auf Anfrage

Unter **Meine Aufträge** eine App und einen Auftrag in eigenen Worten angeben.
**Auftrag vorbereiten** sucht zuerst nach einem lokal erfolgreich bestätigten
Ablauf für exakt dieselbe App und denselben Auftrag (nur äußere Leerzeichen werden entfernt). Ein Treffer
benötigt weder Netzwerk noch KI. Mit **Auftrag starten** wird er lokal geprüft
ausgeführt. Jeder Schritt muss weiterhin am aktuellen Bildschirm bestätigt werden.

Ohne Treffer: **Bildschirm lernen** starten, gewünschte Ansicht öffnen und
innerhalb einer Minute zu Bob zurückkehren. Notwendige Beschriftungen einzeln
auswählen (anfangs keine ausgewählt); die Vorschau zeigt genau Ziel und Felder,
die über Bob an Groq gehen. Erst **Einmal an Groq senden** gibt diese eine Anfrage
frei. Keine Screenshots, kompletten OCR-Texte, Dateiinhalte, Eingabefeldwerte,
Geräte-Zugangsdaten oder Kontoübersichten werden automatisch angehängt.
Die Auswahl ist kein Anonymisierer: auch ein unscheinbares Label kann privat
sein. Deshalb nur unpersönliche Texte auswählen. Screenshot-OCR bleibt lokal;
beliebiges visuelles Verstehen einer Oberfläche durch die externe KI ist
damit noch nicht implementiert.

Der Vorschlag durchläuft getrennte Server- und Handy-Prüfungen. Er erscheint
im Schritteditor; er startet keine Bedienung. Erst der lokale Startknopf gibt
ihn frei. STOPP, Appwechsel oder Verlassen des Editors verwerfen verspätete
KI-Antworten. Eine bereits versandte Anfrage kann nicht zurückgeholt werden.
Keine automatischen Wiederholungen, Anbieter-/Modellwechsel oder Reparaturklicks.

Nur ein komplett am Bildschirm bestätigter Lauf wird automatisch als Erfolg
gespeichert (maximal 20 Einträge, keine stille Verdrängung). Abbruch oder Fehler
entziehen einem passenden alten Ablauf die automatische Wiederverwendung.
Manuelles Speichern erzeugt keinen Erfolgsnachweis. Vorhandene manuelle
Aufträge bleiben kompatibel. Gespeicherte Inhalte liegen privat auf dem Gerät.
Geänderte Oberflächen können einen gespeicherten Ablauf trotzdem scheitern
lassen; Bob stoppt dann.

### Server-Einrichtung ohne kostenpflichtigen Fallback

Fest: Groq openai/gpt-oss-20b, HTTPS-Endpunkt
https://api.groq.com/openai/v1/chat/completions, strukturierte JSON-Ausgabe,
keine Tools, kein Browsing. Diese Funktion verwendet keinen vorhandenen
Gemini-Recherche-Schlüssel.

Auf **bob-push-service**, ausschließlich über die geschützten Server-Einstellungen:

- BOB_WORKFLOW_GROQ_KEY: Schlüssel eines separaten Groq-Free-Kontos.
- BOB_WORKFLOW_GROQ_FREE_ACCOUNT=confirmed-free-no-payment: erst setzen,
  nachdem im Konto Free-Tarif und fehlendes Zahlungsmittel geprüft wurden.
- BOB_WORKFLOW_AI_DISABLED=1: sofortige serverseitige Sperre neuer Anfragen.

Keinen Schlüssel in Chat, Repository, APK oder Log eintragen. Kein Zahlungsmittel
hinterlegen, kein Developer-Upgrade. Nach Möglichkeit Zero Data Retention im
Groq-Konto einschalten; ohne diese Einstellung können Eingaben zur
Missbrauchsprüfung gespeichert werden. Anbieterbedingungen vor Aktivierung
prüfen: https://console.groq.com/docs/billing-faqs und
https://console.groq.com/docs/your-data .

Die Umgebungsvariable ist eine Betreiberbestätigung, **keine technische Abfrage
des Tarifs**. Ein Schlüssel allein beweist nicht, dass ein Konto kostenlos ist.
Wer später selbst einen bezahlten Tarif aktiviert, muss Bob zuvor deaktivieren.
Bob nimmt keinerlei Tarifänderungen vor und hat keinen alternativen kostenpflichtigen
Zugang. Bei fehlender Einrichtung, Quotenende, ungültiger Antwort oder Ausfall
stoppt die Anfrage.

Das gekoppelte Handy fragt über /api/android-workflow/plan an; Cookies allein
reichen nicht. Intern ist zusätzlich das Push-Service-Token nötig. Vor dem
Modellaufruf wird die Geräteberechtigung geprüft und eine PostgreSQL-Reservierung
dauerhaft verbucht: höchstens 20 Anfragen global / 10 je Gerät in 24 Stunden,
mindestens eine Minute globaler Abstand. Wiederholte Request-ID kostet innerhalb dieser 24 Stunden keine
zweite Anfrage. Fehler verbrauchen die Reservierung. Gespeichert werden nur
Zeitpunkt und Hashes, keine Prompts oder Modellantworten. Provider-Drosselung
führt zu keinem Retry.

**Kostenlosen KI-Zugang prüfen** prüft Konfiguration und Kopplung, nicht die
tatsächliche Erreichbarkeit oder Gültigkeit des Provider-Schlüssels.
Ein echter Vorschlag und ein bestätigter Samsung-Lauf sind gesondert zu testen.
Die neue Funktion ist bis zur ausdrücklichen Server-Einrichtung deaktiviert.
Bestehender DEGIRO-Produktleser, Simulationen und Archivarbeiten sind unverändert.

## Ein Start für automatische Aufträge

Die Hauptansicht zeigt jetzt App-Auswahl, Auftrag (Text oder Diktat) und START.
Name, Schrittgrammatik und Einzel-Freigaben sind unter Details weiterhin verfügbar.
Android-Systemleisten und Tastatur werden durch Insets berücksichtigt.

START öffnet die gemerkte App und führt einen bestätigten lokalen Ablauf unmittelbar
aus. Ohne gespeicherten Ablauf wartet Bob bis zu 20 Sekunden auf eine eine Sekunde
lang stabile Ansicht. Eindeutige direkte Schreibaufträge in ein vorhandenes Suchfeld
werden lokal erkannt. Alle Aktionen werden weiterhin am Bildschirm überprüft.

Optional kann der Nutzer KI-Hilfe einmal je App einschalten. Die Freigabe erklärt
vorher den festen Wortschatz: Suche, Suchen, Search, Suchbegriff, Suchfeld,
Search query, Search field, Filter, Filtern. Nur solche Beschriftungen und IDs mit
bekannten Such-/Filter-Endungen werden automatisch übertragen, zusammen mit dem
vom Nutzer eingegebenen Auftrag. Eingabefeldwerte, private Titel, OCR-Dumps,
Screenshots und Dateien werden nicht übertragen. Die Freigabe erlaubt keine
Übertragung beliebiger Bildschirminhalte. Die Aufgabe selbst darf keine privaten
Daten enthalten. Eine Freigabe gilt erst nach dem Dialog und ist widerrufbar.

Pro Start höchstens eine externe Anfrage; kein automatischer Anbieterwechsel,
keine Wiederholung nach Fehler. Der Dienst prüft den Vorschlag unabhängig und
führt nur bekannte Ziele aus. Ein KI-Vorschlag darf die freigegebenen Ziele
nicht durch erfundene zukünftige Feldnamen erweitern. Fehlende/mehrdeutige
Bedienelemente benötigen weiterhin die manuelle Vorbereitung unter Details.
Dieser Modus ist keine beliebige autonome App-Bedienung. Neue automatisch
ausgeführte KI-Pläne benötigen ein prüfbares Schreibziel oder die bereits
unterstützte eindeutige Schrittgrammatik; allgemeine Aufträge werden nicht
durch einen beliebigen sichtbaren Wartezustand als erfolgreich markiert.

Appwechsel, Sperrbildschirm, eigener Touch, veränderte Ansicht während der Anfrage
und STOPP brechen ab. Späte Antworten werden anhand der Sitzung verworfen.
Es gibt keine Fortsetzung nach Prozessneustart. Erfolgreiche Abläufe werden
wie bisher ausschließlich nach bestätigten Ergebnissen gespeichert; es ist kein
Zurückkehren zum Editor nötig, damit Planung und Ausführung fortschreiten.
Ein kurzer lokaler Hinweis zeigt das Ergebnis; der vollständige Status steht
beim Zurückkehren in Bob. Android-Bedienungshilfe muss einmalig vom Nutzer
aktiviert werden. Screenshots bleiben im bisherigen lokalen OCR-Werkzeug.


## Benannte Arbeitsabläufe aus erfolgreichen Aufträgen

- Unter **Meine Aufträge** auf **Gespeicherte Abläufe** tippen, um die Bibliothek
  direkt zu öffnen. Ein vollständiger, bestätigter Auftrag im Verlauf bietet
  **Als Ablauf speichern / ergänzen** an.
- Alternativ schreiben oder diktieren: `Speichere letzten Auftrag als Morgenroutine`.
  Der zuletzt angezeigte vollständig bestätigte Auftrag der ausgewählten App
  wird als lokaler benannter Ablauf gespeichert; ein bestehender Name erfordert
  ausdrückliches Ersetzen. Bei Fehlern wird nichts übernommen.
- `Starte Ablauf Morgenroutine` lädt den eindeutig benannten Ablauf und startet
  ihn über den bestehenden lokal geprüften Ausführer. Unbekannte oder
  mehrdeutige Namen werden nicht als freie Bedienbefehle ausgeführt.
- **An vorhandenen Ablauf anhängen** kombiniert nur Schritte derselben App
  innerhalb der konfigurierten Schrittgrenze. Die Kombination ist ein neuer
  Entwurf: prüfen, ausdrücklich speichern oder lokal testen. Sie gilt noch
  nicht als erfolgreich bestätigter Gesamtlauf.
- Automatisches Speichern und erneutes Validieren verwenden nun die tatsächlich
  eingestellten Schritt- und Speichergrenzen. Der Verlauf bleibt auf 20 Einträge
  begrenzt; benannte Abläufe bleiben davon unabhängig lokal gespeichert.

Keine neue Cloud, keine Terminplanung, keine App-übergreifende Verkettung,
keine Änderung an Broker-Orderfunktionen, PIN-Schutz oder STOPP.
Vor Freigabe sind JVM-/Android-CI und ein Samsung-Gerätetest erforderlich.


## Bob Arbeitszentrale

Die bestehende Aktivität „Meine Aufträge“ erhält die Arbeitszentrale. Keine
zweite Installation, keine neue Cloud, vorhandene Geräte-Einrichtung bleibt.
- **Arbeitsabläufe**: Suche nach Namen/App, Anzeige von geprüftem Ablauf oder
  Entwurf; Start, Bearbeitung und einmaliger Eingabewertwechsel. Der ursprüngliche
  Ablauf wird beim einmaligen Wechsel nicht überschrieben.
- **Routinen / Zeitplan**: Geordnete Auswahl von 2–12 gespeicherten Abläufen,
  auch verschiedener Apps. Die Referenzen sind an den exakten App-/Plan-Hash
  gebunden. Abschnitte werden einzeln durch einen lokalen Tipp gestartet;
  nur ein passender, vollständig bestätigter Lauf schaltet den nächsten frei.
  Fehlender Nachweis, geänderter Ablauf, STOPP oder Prozessneustart bedeuten
  keine automatische Fortsetzung. Routinen bleiben gespeichert, laufender
  Fortschritt ist bewusst nur im Speicher.
- **Täglich erinnern**: Persistierter Android-Job, Prüfung frühestens im
  15-Minuten-Raster, unter Doze ggf. später. Benachrichtigung öffnet den Zeitplan,
  startet aber keine Bedienung. Benachrichtigungsfreigabe ist nötig. Keine
  exakten Alarme oder automatisch gestarteten fremden Apps.
- **Fehler**: Lokale Diagnose und passende feste Verbesserungsvorschläge.
  Bestehende technische, datensparsame Handy-Telemetrie bleibt erhalten; die
  Höchstzahl 48 Schritte wird jetzt auf Handy und Server einheitlich geprüft.
  Keine automatische ungetestete Reparatur und keine Übertragung privater
  Arbeitsabläufe. Die tatsächliche Verarbeitung durch die zentrale
  Fehlerverwaltung ist separat nach Server-Rollout zu prüfen.

Abnahme: Suchliste, Speichern/Laden, unverändertes Original bei Parameterwechsel,
zwei unterschiedliche Apps, Fehler/STOPP/Prozessneustart, fehlender oder
fremder Nachweis, geänderte Routine, Notification-Permission und Zustellung
nach Neustart; vollständige Android- und Server-CI, signierte APK, Samsung.


## Screenshot als neuer oder zusätzlicher Arbeitsschritt

In der Arbeitszentrale App auswählen, **Bild +** antippen und einen Screenshot
auswählen. Bedienung schreiben oder diktieren, z. B. „Drücke auf das Suchfeld
und gib Gold ein“. Bei einem Klick ohne eindeutigen Erfolgsnachweis kann Bob
nach dem erwarteten Text oder einem zweiten Screenshot fragen. Bei einem
Symbol ohne lesbare Beschriftung zunächst „Symbol erklären und lernen“ nutzen.
Die Texterkennung bleibt lokal; Screenshots sind niemals Befehlsquellen.

Nach **Senden** wird der erkannte Plan angezeigt, ohne schon auszuführen:
- **Jetzt ausführen**: bestehender lokal geprüfter Ausführer.
- **Neu speichern**: Namen vergeben, Schritte prüfen und lokal speichern.
- **Einfügen**: vorhandenen Ablauf derselben App wählen, Position vor dem
  ersten oder nach einem beliebigen Schritt wählen, vollständigen Plan prüfen
  und ausdrücklich speichern. Abbruch lässt die Vorlage unverändert; ein
  zwischenzeitlich geänderter Datensatz wird nicht überschrieben.
  Geänderte Abläufe sind ungetestete Entwürfe und werden nicht als geprüft
  markiert. Die bestehende Schrittgrenze und alle Schutzregeln gelten weiter.
  Routinen mit altem Fingerprint müssen neu zusammengestellt werden.

Der komplette Screenshot wird nicht Bestandteil der gespeicherten Arbeitsfolge.
Gespeichert werden nur die explizit gewählten Schritte; gelernte Symbole
verwenden weiterhin das separate lokale Bildmuster. Keine beliebige
visuelle KI oder Freigabe für Broker-Orders. Geräte-/CI-Abnahme steht aus.


## Weitere Automatisierung: Beobachtungsroutine und lokale Wartung

Eine Routine, die ausschließlich Warte-/Beobachtungsschritte in Nicht-DEGIRO-
Apps enthält, kann nach bewusstem lokalem Start automatisch von Abschnitt zu
Abschnitt wechseln. Alle Referenzen werden vor dem Start gegen ihren
Fingerabdruck geprüft; insgesamt gelten die eingestellten Schritt- und
Sitzungsgrenzen. Jeder nächste Abschnitt setzt einen bestätigten vorherigen
Abschnitt, eine entsperrte Ansicht und unveränderte Sitzung voraus. STOPP,
App-Wechsel durch den Besitzer, fehlender Nachweis oder Fehler beenden den
Lauf. Keine selbstständigen Klick-/Schreibaktionen über App-Grenzen, kein
automatischer Brokerstart und keine Fortsetzung nach Prozessneustart.

Der bestehende persistierte lokale Android-Job überprüft regelmäßig die
Arbeitsbibliothek (mindestens 15 Minuten Abstand, Android kann verzögern).
Ungültige Erfolgsauszeichnungen werden zurückgesetzt; keine gespeicherten
Anweisungen werden gelöscht oder geändert. Die Fehleransicht zeigt das
Prüfergebnis. Zeitgesteuerte Fremd-App-Ausführung bleibt eine Erinnerung
mit bewusstem Start, nicht ein Hintergrund-Bedienauftrag.

Die vorhandene technische Workflow-Telemetrie wird weiterhin verwendet.
Ende-zu-Ende-Übernahme in Bobs zentraler Fehlerverwaltung muss nach CI,
Server-Rollout und Geräteprüfung nachgewiesen werden. Vollautomatische
Reparatur beliebiger Bedienabläufe ohne nachgewiesenen Ersatz ist nicht
implementiert.

## Arbeitszentrale auf dem Samsung prüfen

Über **Übersicht** sind Aufträge, Arbeitsabläufe, Arbeitsgedächtnis, Lernen,
Screenshot-Anweisungen, Routinen, Zeitplanung, Einstellungen, Verlauf und
Fehlerzentrale erreichbar. Im Arbeitsgedächtnis lässt sich die automatische
Aufnahme erfolgreicher Aufträge in die Bibliothek umschalten. Der lokale
Verlauf steht in beiden Betriebsarten zur Verfügung.

1. Eine harmlose Ziel-App auswählen. Einen Screenshot anhängen, eine
   Schaltfläche benennen und ihr sichtbares Ergebnis angeben. Erst der Tipp
   auf **Jetzt ausführen** startet die Prüfung.
2. Einen bestätigten Auftrag als „Morgenroutine“ speichern. Bob schließen,
   wieder öffnen und „Starte die Morgenroutine“ senden. Im Verlauf die
   bestätigten Schritte ansehen.
3. Einen Screenshot-Schritt in die Mitte einfügen. Der geänderte Plan muss
   als Entwurf erscheinen. Über den Bibliothekseintrag die geprüfte Version
   ansehen und wiederherstellen. Pro Ablauf bleibt die letzte geprüfte
   Vorgängerversion lokal erhalten. Die Wartung kann sie zurückholen, wenn
   der aktive Befehlssatz strukturell ungültig wurde.
4. Unter Zeitplanung Wochentage und Uhrzeit wählen. Frühere tägliche
   Erinnerungen gelten weiterhin an allen sieben Tagen. Android darf die
   Zustellung verzögern. Ein Hinweis startet keine Bedienung.
5. Eine Beobachtungsroutine starten und **STOPP** drücken. Im Verlauf prüfen,
   dass danach kein weiterer Abschnitt beginnt. Anschließend eine vorhandene
   Funktion wie den Produktleser separat öffnen und ihre Einstellungen prüfen.

Bei aktivierter, gekoppelter Handy-Diagnose gehen technische Fehler über
die bestehende Meldestrecke in den privaten zentralen Fehlerzähler. Dieser
erhält einen festen Fehlercode und die Ereigniszeit. Wiederholte Meldungen
des gleichen Ereignisses erhöhen den Zähler nur einmal. Bewusster STOPP
und geschützte Ansichten zählen dort nicht als technische Fehler.


## Universeller Integrationsauftrag

Der Befehl `Speichere das, was wir gerade entwickelt haben, und integriere es in <Name>` ist nicht auf die Morgenliste beschränkt. Er verwendet ausschließlich den jüngsten vollständig bestätigten lokalen Auftrag. Bei gespeicherten Einzelabläufen derselben App wird der Baustein gemeinsam mit der erweiterten unbestätigten Vorlage gespeichert; die bisherige geprüfte Version bleibt wiederherstellbar. Bei einer gespeicherten Routine (auch mehrere Apps) wird eine separat benannte erweiterte Routine mit bestehenden Abschnittsreferenzen angelegt. Der ursprüngliche Zeitplan bleibt unverändert. Bei fehlgeschlagener Speicherung der neuen Routine kann der bereits separat gespeicherte Baustein erhalten bleiben; die Oberfläche meldet dies ausdrücklich. Kein automatischer Start.

Fest programmierte Handy-Funktionen werden über den bestehenden Capability-Katalog erkannt, sind aber noch nicht editierbar. Für Produktleser, serverseitige Marktanalyse, Forschung, Fehlerzentrale, Archivierung und Push sind explizite versionierte Integrationsschnittstellen mit typisierten Eingaben, Ergebnisbelegen, Rückfall und eigener Abnahme erforderlich. Diese serverseitigen Ziele sind nicht durch den lokalen Android-Editor ausführbar. Keine freie Codeausführung, keine automatische Änderung von Zugangsdaten, Zeitplänen oder verbindlichen Transaktionen. Die vorhandene Arbeitszentrale bleibt der einzige Einstieg.

### Ein Befehl genügt

`Speichere das Gelernte und integriere es in <Name>` speichert einen eindeutigen Integrationsentwurf direkt. Bei einem gespeicherten Ablauf oder einer Routine muss die Anschlussstelle eindeutig aus einem beobachteten Ergebnis hervorgehen oder der Besitzer ausdrücklich anhängen sagen; ansonsten wird einmal die Position abgefragt. Identische erweiterte Routinen werden wiederverwendet. Für bekannte native und Serverziele wird der offene Integrationswunsch lokal ohne zusätzlichen Speicherdialog abgelegt. Speichern bedeutet weder eine erfolgreiche Funktionsabnahme noch automatische Aktivierung. Die bestehenden Ausführungsregeln, Zeitpläne und serverseitigen Funktionen werden nicht erweitert.
