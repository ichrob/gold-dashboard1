# Bob: Fehlererkennung, Selbstheilung und KI-Hilfe

## Automatischer Ablauf

1. Beim Start und in der öffentlichen Gesundheitsprüfung von Bob werden bekannte Hintergrund-Worker geprüft. Gestoppte Worker (Marktdatensammlung, Fibonacci-/Trade-Überwachung, Strategieforschung) dürfen nur über die bereits vorhandenen Startfunktionen neu gestartet werden; der Versuch ist auf einmal pro 180 Sekunden und Fehlertyp begrenzt.
2. Ein unabhängiger GitHub-Workflow (`.github/workflows/bob-self-healing.yml`) kontrolliert Bob, die Hintergrundüberwachung und den Push-/Datenbankdienst alle zehn Minuten. Bei einem Fehler erfolgt nach 15 Sekunden ein weiterer Check.
3. Ist die Störung weiterhin vorhanden, legt der Wächter **eine** offene GitHub-Issue mit dem Titel `[Bob KI-Hilfe] Ungelöste Gesundheitsstörung` an. Bestehende offene Issues werden nicht dupliziert. Sobald die überwachten Dienste wieder gesund sind, wird die Issue automatisch geschlossen und bleibt als Archiv erhalten.
4. In Bob: **Fehlerüberwachung & Selbstreparatur** aufklappen, aktuellen Zustand ansehen, **KI-Hilfebericht kopieren** und in ChatGPT senden. Alternativ die entsprechende GitHub-Issue öffnen.

## Grenzen und Datenschutz

Das GitHub-Repository und seine Issues sind **öffentlich**. Die automatisch angelegten Issues enthalten deshalb nur feste Diagnosecodes, Prüfuhrzeit und den Standard-Arbeitsauftrag. Keine Logs im Rohformat, Personendaten, privaten Produktlisten, Zugangsdaten, Tokens, Handelsinformationen oder Transaktionen.

Der Ereignisverlauf im Bob-Webprozess ist flüchtig und wird bei einem Neustart zurückgesetzt. Die GitHub-Issues sind das dauerhafte Archiv externer Störungen. GitHub Actions können mit Verspätung laufen oder selbst vorübergehend ausfallen. Der Takt ist also keine garantierte Überwachung im 10-Minuten-Sekundentakt.

Bob führt **keine selbstständigen Codeänderungen, Echtgeldorders oder Änderungen von Handelsstrategien/Risikoregeln** durch. Die automatischen Maßnahmen sind auf sichere Neustarts und vorhandene Datenabruf-Wiederholungen beschränkt. Unbekannte Probleme werden für die spätere KI-Unterstützung dokumentiert. Ein automatischer Aufruf eines kostenpflichtigen KI-Modells ist nicht erforderlich und nicht eingerichtet.

## Technische Prüfung

- Unit-Tests: `python -m unittest test_bob_self_healing.py`
- Gesamttests: GitHub-Workflow `Bob CI`
- GitHub → Actions → `Bob independent self-healing escalation` → `Run workflow` für eine manuelle unabhängige Probe
- GitHub → Issues → Titel `Bob KI-Hilfe` für das Archiv.

Zusätzliche Render-Umgebungsvariablen sind nicht erforderlich. Der Wächter nutzt das von GitHub Actions bereitgestellte `GITHUB_TOKEN` mit begrenzter Berechtigung `issues:write`.

## Vorbereiteter externer Reparatur-Executor (01.12.2026)

Bestandsgrenzen vor dem Cutover:

- `server.py` führt im Modus `local` alle 30 Sekunden Worker-Neustartbewertung,
  `market_recovery.tick()`, Gesundheitsklassifikation und
  `diagnostic_history.health()` aus. Dadurch entstehen auch die lokalen
  Wiederholungsprüfungen und Journalereignisse.
- `bob_problems.py` liest den sanitisierten, von GitHub Actions erzeugten
  `bob-status/problem-index.json`, fällt begrenzt auf die öffentliche
  GitHub-Issue-Liste zurück und zeigt bei Ausfall einen alten oder unbekannten
  Stand statt einer falschen Null.
- `.github/workflows/bob-self-healing.yml`, `bob_issue_watchdog.py` und
  `bob_ai_coordination.py` bilden bereits den kostenlosen externen Pfad für
  Zwei-Poll-Erkennung, kanonische Fehler-ID, Deduplikation, Issue-Status und
  Reparaturübergabe. Bestehende CI-/PR-Workflows bleiben für Code und Tests
  zuständig; es wird kein weiterer Wächter angelegt.
- `bob_repair_store.py` puffert Render-Ereignisse und sendet sie über den
  Push-Dienst. Die vorhandene externe Source-State/Turso-Stagingstrecke aus
  #2315 ist noch kein bestätigter produktiver Journal-Cutover; sie bleibt bis
  zu Kapazitäts-, Zugriffs-, Restore-, ACK- und Reader-Nachweis unaktiviert.

Der bestehende GitHub-Workflow bleibt der einzige externe Wächter. Er prüft
allowlistierte Gesundheitscodes, dedupliziert kanonische Issues und erstellt die
sanitisierte Reparaturübergabe. Eine vorhandene Übergabe gilt nur dann als
Quittung, wenn ihr Kommentar vom Repository-Eigentümer oder vom
GitHub-Actions-Bot stammt. Fehler dieses Übergabeschritts lassen den Workflow
fehlschlagen; sie werden nicht als erfolgreicher Wächterlauf verdeckt.

`BOB_REPAIR_SUPERVISION_EXECUTOR=external` ist ein vorbereiteter, nicht
automatisch aktivierter Umschalter. Erst nach Ende-zu-Ende-Abnahme stoppt er im
Render-Prozess die regelmäßige Neustartbewertung, Recovery-Berechnung,
Diagnosejournal-Persistenz und Reparaturereignis-Persistenz. Passive `/health`-
Erkennung und die Live-Funktionsabnahme bleiben erhalten. Ein leerer oder
ungültiger Wert fällt sicher auf `local` zurück und kann Render nicht unbemerkt
abschalten.

Vor Aktivierung sind mit einer echten Fehler-ID nachzuweisen: genau eine
GitHub-Übergabe, wiederholter Lauf ohne Duplikat, Wiederanlauf nach unterbrochener
Zustellung, sichtbarer Workflowfehler bei fehlender Quittung, Rollback auf
`local` sowie ein Vorher-/Nachher-Vergleich der Render-Prozess- und DB-Last.
Turso oder Aiven dürfen das private Journal erst übernehmen, wenn aktueller
Zugriff, Kapazität und Restore belegt sind; für Aiven gilt zusätzlich mindestens
25 Prozent freie RAM-Reserve. Bis dahin bleibt der Umschalter auf `local`.


## Eigene Sparte „Problem“ (12.10.2026)

Im mobilen Hauptmenü von Bob gibt es einen zusätzlichen Reiter **Problem**.
Daneben steht eine rote Zahl für die Anzahl der **offenen, dauerhaft gespeicherten KI-Hilfeanfragen**:
- Erstes ungelöstes Problem: **1**
- Zweite unabhängige Fehlerart: **2**
- Weitere Fehler: **3, 4, …**
- Nach unabhängig bestätigter Behebung sinkt die Zahl wieder; das Archiv bleibt auf GitHub erhalten.
- Das reine Lesen der Meldung löscht sie nicht.

Jeder Diagnosecode erhält beim unabhängigen Wächter seine **eigene GitHub-Issue** mit sanitisiertem Standardbericht; dieselbe weiterhin aktive Fehlerart wird nicht dupliziert. Unter `Problem` erscheinen pro Fall Erkennungszeit, Fehlerbeschreibung, GitHub-Link und **KI-Hilfebericht kopieren**. Der vorherige Bereich `Fehlerüberwachung & Selbstreparatur` befindet sich jetzt ebenfalls in dieser Sparte.

Der authentifizierte, lesende Endpunkt `/api/problems` lädt ausschließlich GitHub-Issue-Titel aus einer festen Allowlist und liest weder Freitexte noch fremde Issues aus. Servercache 90 Sekunden. Bei GitHub-Ausfall zeigt Bob „nicht erreichbar“ oder „letzter Stand“, **niemals fälschlich 0**. GitHub Actions prüft weiterhin ungefähr alle 10 Minuten: neue Fälle können dadurch mit Verzögerung angezeigt werden.

Der Zähler bedeutet **noch offene KI-Hilfeanfragen**, nicht ungelesene Meldungen. Bei 0 ist die Zahl ausgeblendet. Keine Veränderung am Trading oder den Risikoregeln.

## Zeitstempel und dauerhafte Erfolgsstatistik (12.10.2026)

Im Menüpunkt **Problem → Offene KI-Hilfeanfragen** wird die letzte erfolgreiche Abfrage der GitHub-Issue-Liste mit **Datum und Uhrzeit in Europe/Zurich** angezeigt. Für jeden einzelnen Eintrag werden **Erkannt** und **Letzte Änderung** getrennt ausgewiesen. Während einer Störung zeigt die Oberfläche weiterhin den Zeitpunkt der letzten bestätigten Aktualisierung, nicht fälschlich die aktuelle Uhrzeit.

Unter **Bobs automatische Fehlerbehebung** werden vier Kennzahlen aus dem privaten PostgreSQL-Archiv angezeigt:
- **Selbstständig erkannt**: dokumentierte Störungsereignisse aus den überwachten Komponenten, keine absolute Zahl aller Codefehler.
- **Selbst repariert · geprüft**: ausschließlich Worker-Neustarts, die nach dem Versuch in mindestens zwei Prüfungen mit mindestens 20 Sekunden Abstand als gesund bestätigt wurden.
- **Ohne bestätigten Neustart wieder gesund**: Probleme, die später nicht mehr festgestellt wurden; eine von Bob verursachte Reparatur wird damit ausdrücklich **nicht** behauptet.
- **Reparaturversuche**: angestoßene, erlaubte Neustarts (einschließlich erfolgloser Versuche).

Der neue Zähler startet **erst ab Aktivierung der dauerhaften Erfassung**; ältere flüchtige Ereignisse können nicht nachträglich vollständig rekonstruiert werden. Aufbewahrung im bereits bestehenden privaten PostgreSQL ohne automatische Löschung dieser kleinen, strikt standardisierten Ereignisse. Die Daten bleiben bei regulären Render-Neustarts erhalten. Ein asynchroner Ereignispuffer versucht die sichere Zustellung erneut, ist aber während eines vollständigen App-Ausfalls selbst nicht lückenlos. Bei Datenbankausfall erscheinen ausdrücklich **unbekannte/alte Werte**, keine erfundenen Nullen.

Der unabhängige GitHub-Wächter bleibt für nicht behobene KI-Hilfeanfragen zuständig. Der neue lokale 30-Sekunden-Wächter erkennt abgestürzte Worker auch bei geschlossener App und versucht ausschließlich die bekannten idempotenten Restart-Methoden. **Keine** selbstständigen Quellcodeänderungen, Trades oder neue externe Kosten.


## Automatic product-source and retained-list recovery (14 October 2026)

New checksum-valid SG-family identities (FC/FD/FE/FG/SQ) are looked up by exact ISIN. A German identity HTTP 404 triggers one Swiss lookup; a verified market is remembered for the process lifetime. Each response still has to match ISIN, issuer product ID, market, currency, classification and Gold underlying. Access denials, malformed responses and mismatched market replies do not trigger country fallback. Native CHF observations use the existing dated FX conversion rules.

When Bob is open, stored original list images containing invalid ISIN rows are reread automatically after startup/upload and at most once per 30 minutes. The reread must retain all known IDs and provide a unique checksum-valid confusable-glyph correction with matching direction. Corrected rows are then checked through the normal issuer refresh. Valid product evidence, original files and upload timestamps are retained; rereading never refreshes source clocks. Concurrent uploads or manual edits invalidate an in-progress reread. Unresolved rows remain blocked. This browser-side OCR cannot run while the app is closed; server-side source retrieval continues through the existing background workflow.

## Gesamtprüfung aller acht Bob-Bereiche (15.10.2026)

Im Menü **Problem** zeigt die standardmäßig eingeklappte **Gesamtprüfung** einen Status für Übersicht/Marktanalyse, Gold-Hebelprodukte, Mein Trade, Vollautomatisch, Zukunft, YouTube/Recherche, Lernen/Simulationen und Problem/KI-Hilfe. Die Gesamtprüfung wird erst nach Aufbau der Navigation ausschließlich dort eingebunden; zusätzliche Bereichszeichen im mobilen Menü entfallen. Im aufgeklappten Menü gilt: **✓** für belegte Prüfungen, **⚠** für Probleme und **?** für fehlende Nachweise. Auch wenn etwa der Feed erreichbar ist, gelten unbestätigte Untertitel, simulierte Ausführungen oder eine ungeprüfte Stop-Loss-Position **nicht** als fehlerfrei. Ein Haken ersetzt niemals eine Produkt-/Handelsfreigabe.

Der Browser prüft beim Anzeigen von Bob und dann etwa alle zwei Minuten, solange die App sichtbar und angemeldet ist. Dafür verwendet er die bereits vorhandenen lesenden Endpunkte für System/Markt, Hintergrundüberwachung, Live-Analyse, privaten Produktbericht, Videorecherche, Zukunftsforschung und das öffentliche KI-Hilfe-Archiv. Er ändert keine Trade-/Risikoregeln, veröffentlicht keine ISINs und verschickt keine Push-Nachrichten. Ohne laufenden Browser bleibt der bereits existierende **unabhängige** GitHub-Gesundheitswächter zuständig; die neue Gesamtprüfung ist keine dauerhafte vollständige Funktionstestabdeckung aller Browser-/Brokerabläufe.



## Rueckkanal ChatGPT ↔ Bob und Handy-Anzeige (15.10.2026)

Die bestehende GitHub-Action `.github/workflows/bob-self-healing.yml` erfasst technische Stoerungen ca. alle 10 Minuten und legt pro allowlistiertem Fehlertyp eine sanitisiert oeffentliche Issue `[Bob KI-Hilfe] …` an. Zusaetzlich kann ein eigenstaendiger ChatGPT-Reparaturwaechter diese offenen Issues einmal pro Stunde ueber separat verbundene GitHub- und Render-Werkzeuge bearbeiten. GitHub-Action und ChatGPT-Waechter sind unterschiedliche Prozesse; ein GitHub-Issue allein startet keine neue ChatGPT-Sitzung.

Der ChatGPT-Waechter kann bei einem bereits existierenden, offenen Issue einen dieser **exakten Marker** in die Issue-Beschreibung eintragen; immer nur ein aktueller Statusmarker, alleine in eigener Zeile:

- `<!-- BOB_KI_STATUS:in-progress -->` — KI prueft die Ursache
- `<!-- BOB_KI_STATUS:testing -->` — Reparatur in technischer Pruefung
- `<!-- BOB_KI_STATUS:waiting-for-evidence -->` — Originalnachweis fehlt weiterhin
- `<!-- BOB_KI_STATUS:waiting-for-review -->` — Aenderung wartet auf Freigabepruefung

Ohne gueltigen Marker wird in Bob **Wartet auf KI-Pruefung** gezeigt, selbst wenn das Issue schon lange existiert. Die Statusanzeige ist *kein Nachweis*, dass die automatische Aufgabe bereits gelaufen ist oder eine Reparatur funktioniert. Bei Erfolg muss die KI sichere Aenderungen testen, die PR/Deployment referenzieren und den Befund im Issue dokumentieren. Eine technische Health-Wiederherstellung kann die vorhandene GitHub-Action nach bestaetigter Nachpruefung schliessen; fehlende Produkt-Originalnachweise niemals allein wegen fehlender Fehlercodes schliessen.

Bobs mobiles **Problem**-Panel liest ausschliesslich die exakt erlaubten Marker aus Issue-Beschreibungen vom Repository-Eigentuemer bzw. GitHub-Actions-Bot. Rohe Freitexte, Logs und sonstige Daten werden **nicht** an die UI weitergereicht. Der Browser-Fallback folgt derselben Marker-Allowlist. Kein KI-Status verleiht Handelsfreigabe; unveraenderte Sicherheitsgrenzen gelten. Bei fehlender GitHub-Verbindung zeigt die Anzeige alte/ungewisse Daten statt einer erfundenen Erfolgsmeldung.

Die automatische ChatGPT-Pruefung ist auf hoechstens stuendlich konfiguriert; Laufzeiten, verfuegbare App-Werkzeuge und moegliche Host-Berechtigungsabfragen sind nicht garantiert. Der Nutzer moechte ausschliesslich Status in **Problem**, keine allgemeinen ChatGPT-Pushs oder E-Mails fuer diese KI-Hilfe. Es gibt keine unaufgeforderte Uebertragung privater ISIN-Listen, Zugangsdaten oder Rohlogs in oeffentliche GitHub-Issues.


## Verbindlich abgeschlossene Anbieterentscheidungen (16.10.2026)

Auf ausdrücklichen Nutzerwunsch gelten die Supadata-Korrespondenz, der nicht
angebotene separate SG-Datenfeed und die Onvista-Freigabe als abgeschlossen.
Die früheren Fälle #42, #351 und #353 sind keine laufenden Warteaufträge.
Keine routinemäßige Prüfung auf Antworten und keine erneuten Problemmeldungen
allein wegen ausbleibender Anbieterantworten oder fehlender separater Feeds.
Onvista bleibt aus automatisierten Abfragen ausgeschlossen. Die vorhandene
Quellenkombination wird weiter verwendet. Neue belegte Fehler dieser Quellen
und konkrete fehlende Produktfelder bleiben eigenständige technische Fälle;
die Entscheidung ersetzt keine Originalzeit, Datenfreigabe oder Brokerquote.
Die drei ChatGPT-Wächteraufträge wurden entsprechend aktualisiert.

### Isolated product-source repair (19 October 2026)

Unexpected exceptions in optional comdirect/Swissquote fetches and comdirect,
finanzen and Swissquote enrichment no longer abort all remaining product sources.
Each failing stage retains the unmodified input; independent sources continue.
Retries occur on subsequent normal product refreshes after 30, 60, 120, 240,
then at most 300 seconds. State is bounded to 256 stage/product entries per
process and resets on deployment. Existing source caches and request limits remain.
No additional worker, external AI service or subscription is needed.

Private product details and the manually shared report expose fixed stage/status
codes. `call-restored` means a call returned a structured response, not that the
source delivered fresh or complete evidence. Existing product validation remains
mandatory; failed mandatory validators are not bypassed, and an optional source
exception cannot grant eligibility. No source timestamp, KO/stop rule, executable
broker proof, or trading permission is invented or relaxed. This mechanism does
not rewrite code automatically; new parser bugs still require a tested release.

### Evidence-checked product repair memory

The existing private audit JSON now persists a bounded repair plan and source
success counts per listed ISIN. Missing proof codes select quote, leverage,
contract-term or identity checks. Exclusions are never treated as repairable
permissions. No private identifiers are added to public diagnostics.

A cleared diagnostic alone is not a verified repair. Quote/leverage/identity
recovery requires two fresh observations with advancing source timestamps,
separated by at least 20 seconds. Static contract terms require valid reviewed
source evidence and repeated checks at least 20 seconds apart. Recurrence,
missing evidence or a changed source resets confirmation. Cached quotes cannot
increase success counters. Remembered source assistance is observational, not
proof that a particular retry caused the recovery.

The source counts and last twelve verified events survive deployments in the
existing audit store. Reuploading a list retains history for matching ISINs but
resets unresolved incident tracking. The paper worker restores current saved
priorities before normal product refreshes; reports older than three minutes
cannot activate priorities. Successful alternative sources are prefetched first;
all approved sources, issuer preference and evidence validators remain in place.
The paper cache refresh also isolates optional source exceptions, as the main
product path already does. No new paid service, separate worker or unconstrained
code-writing agent is enabled. New code fixes still use tested PRs.

### Auxiliary worker recovery and restart budget

The scanner watchdog now supervises three existing idempotent starts separately:
CFD collection, spot previous-close display and the shadow source comparison.
A stopped child can be restarted even while its parent collection thread remains
alive. A live but stalled thread is never forcibly replaced or duplicated.
Monitoring is disabled when automatic collection is disabled.

Successful recovery requires two distinct completed work timestamps after the
restart, repeated health confirmation at least 20 seconds apart and acceptable
operational state. A comparison additionally needs a loaded archive. This proves
operational recovery, not price accuracy, trading eligibility or profitability.
No new source endpoints, frequencies or trading rules are introduced.

Every allowlisted restart has a three-minute cooldown and a maximum of three
attempts in a rolling 30-minute window per process. Further starts pause until
the window permits a retry; only verified recovery clears the budget early.
The pause is recorded once, with no exception details. Pending repairs remain
visible to the independent GitHub/ChatGPT watchdog even when the thread is alive.
The event history is persisted through the existing private event store; restart
budgets themselves are process-local and reset on deployment.

The product comparison task now releases its admission lock if thread creation
fails, so the next normal bundle can retry rather than remaining permanently
blocked. This path never creates trades or changes stops.


## Erweiterung: sechs Wiederherstellungsaufgaben

- Gezieltes Nachladen: Der bestehende Vierer-Pool priorisiert im aktuellen privaten
  Prüfbericht erkannte Reparaturen nach aktiven Positionen. Ab 90 Sekunden werden
  ältere Anfragen zuerst bedient, damit keine Produkte verhungern. Mindestabstand
  30 Sekunden und Quellen-Caches bleiben bestehen; keine zusätzlichen Abrufdienste.
- Fortsetzen: Produktlisten/Prüfpläne und Vergleichsaufträge werden weiterhin aus
  den vorhandenen Datenbankbeständen neu ausgewertet; Vergleichs-INSERTs sind
  idempotent. Gespeicherte zulässige MCO-Videos werden auch bei ausgefallenem
  Listenabruf erneut durch den bestehenden Untertitel-/Zusammenfassungspfad geprüft.
  Unterbrochene summary-pending-Reservierungen dürfen nach fünf Minuten erneut
  laufen. Versuche werden VOR dem Netzaufruf dauerhaft gezählt (maximal drei in
  der bestehenden Wiederholungsperiode, unveränderte Tages-/Minutenkontingente).
- Gemeinsame Ursachen: Drei verschiedene Produkte mit Ausnahme im gleichen
  Quellenadapter binnen zwei Minuten pausieren diesen Adapter zwei Minuten.
  Andere Quellen bleiben verfügbar. Das ist ein gemeinsames Fehlersymptom,
  keine bewiesene Grundursache. Status enthält keine privaten Produktkennungen.
- Rücknahme: Optionale Anreicherungen erfolgen auf Kopien. Exceptions, ungültige
  Resultate sowie veränderte/verlorene ISIN verwerfen die komplette Änderung;
  vorherige Beobachtungen behalten ihren Originalzeitpunkt. Kein alter Kurs wird
  dadurch aktuell. Code-Regressions-Reverts übernimmt der bestehende stündliche
  KI-Reparaturwächter nur gezielt über PR/Tests/CI/Liveprüfung, kein pauschales
  Deployment- oder Datenbank-Rollback.
- Lernen: Bestätigte Quellen-Erholungen verbessern die gespeicherte Priorität.
  Eine neue Quellenstörung senkt ihren Wert einmal je Episode; wiederholte
  identische Wartemeldungen bestrafen sie nicht erneut. Es werden keine
  Handelsregeln gelernt oder verändert.
- Selbstkontrolle: repairSupervision meldet den Abstand zum letzten vollständig
  beendeten Reparaturprüflauf. Nach Startphase sind über 150 Sekunden ohne
  Abschluss ein eigener Fehler, auch wenn der Thread noch lebt. Der unabhängige
  GitHub-Wächter erkennt ihn auch außerhalb der Handelszeiten. Health-Aufrufe
  ersetzen keine Fortschrittsmeldung. Der stündliche KI-Wächter prüft zusätzlich
  den letzten erfolgreichen GitHub-Wächterlauf (Grenze 45 Minuten).

Laufzeit-Quellenpausen und Heartbeats sind pro Prozess; Produkt-Lernhistorie,
Zusammenfassungsversuche, Listen und Vergleiche nutzen bestehende Persistenz.
Tests simulieren die Ausfälle; ein grüner Live-Health ist kein Nachweis, dass alle
privaten Produktlücken oder jede zukünftige Störung gelöst sind.
