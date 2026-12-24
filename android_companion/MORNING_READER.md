# Morgenliste lesen

## Ein Knopf für den gesamten Gold-Produktablauf

Auf der **Startseite von Bob Handy** steht jetzt oben der Knopf
**„▶ Bob starten · DEGIRO, Gold und fehlende Werte“**.
Er ist eine ausdrücklich vom Nutzer ausgelöste lokale Aktion, keine Fernanmeldung.

- Wenn die verschlüsselte PIN bereits auf diesem Gerät eingerichtet und der
  Tastaturtest bestätigt ist, öffnet Bob DEGIRO, schließt ausschließlich bekannte
  Anmeldedialoge, versucht die gespeicherte PIN genau **einmal** und wartet auf
  den bestätigten DEGIRO-Marktscreen. Die PIN wird nicht an Bob, GitHub oder
  Render übertragen. Ohne gespeicherte PIN muss DEGIRO bereits angemeldet sein.
- Erst nach dem bestätigten Anmeldeschritt sucht Bob **Gold →
  Hebelprodukte**, nimmt die zehn Listenbilder-Einträge auf und wartet auf
  die authentifizierte Serverbestätigung der aktuellen Zehnerliste.
- Der Server sendet einen **ISIN-genauen Feldplan** für aktuell fehlende
  Geld-/Briefwerte, Original-Anzeigezeiten, Hebel, KO, Basispreis,
  Bezugsverhältnis oder Währung zurück. Nur diese ISINs werden anschließend
  gezielt geöffnet, je höchstens zweimal geprüft und als originalzeitlich
  gekennzeichnete, ungeprüfte Handy-Beobachtung gespeichert.
- Nach Abschluss läuft die vorhandene automatische Detailübertragung.
  Ein abgelehnter oder veralteter Original-Batch bleibt in der lokalen
  Warteschlange und wird nicht mit einer anderen Liste vermischt.
- Der gesonderte Knopf **„DEGIRO-Leser · Einrichtung und Einzelprüfungen“**
  bleibt für Einrichtung, manuelle Wiederaufnahme und technische Diagnose.

Voraussetzungen: eingerichteter Lesedienst, mit Bob gekoppeltes Handy, bei
PIN-Automatik sicher hinterlegte lokale PIN und erfolgreich geprüfte Tastatur,
entsperrtes Samsung. STOPP, Sperrtaste, unbekannte Anmeldeseite, fehlende
Brokeroberfläche oder eine Ordermaske beenden den Lauf; nie mehrfach
PIN raten, nie Orders auslösen. Jede neue Android-Version braucht die
signierte APK und eine Prüfung am realen Gerät. CI bestätigt nur den Codepfad,
nicht den Erfolg auf dem Samsung.

Bob Handy übernimmt die zuletzt bei Bob gespeicherte Morgenliste über den angemeldeten Browser. Die APK bleibt ohne Internetberechtigung. Es werden keine Broker-Orders bedient.

1. Aktuelle signierte Bob-Handy-Version installieren. Android-Lesedienst einschalten; in DEGIRO und im Browser bei Bob anmelden.
2. In Bob Handy **Morgenliste automatisch von Bob holen und lesen** wählen. Bob lädt höchstens zwölf eindeutige ISINs aus einer maximal 24 Stunden alten Liste. Falls der Browser den App-Wechsel blockiert, den angezeigten Übergabelink antippen.
3. Entsperrtes Handy während des Laufs nicht bedienen. Bob sucht jeweils die exakte ISIN, liest Kurse und Produktparameter und prüft die ISIN nach dem Scrollen erneut. Höchstens zwei Versuche pro Produkt, 60 Sekunden pro Versuch und 15 Minuten je Lauf. Die Sperrtaste oder STOPP hält den Lauf an.
4. Ergebnisse werden vor dem nächsten Produkt lokal gespeichert. Am Ende öffnet Bob Handy den Browser zur Übertragung. Ein Timeout lässt die Ergebnisse gespeichert. **Gespeicherten Listenlauf an Bob übertragen / erneut versuchen** wiederholt die Übertragung. **Unterbrochenen Listenlauf fortsetzen** prüft nur noch unvollständige Produkte mit einem neuen begrenzten Versuchskontingent.
5. Im Bob-Bereich DEGIRO zeigt **Morgenliste automatisch lesen** Ergebnisse, fehlende Felder und Fehler. Die private KI-Diagnose enthält zusätzlich `androidReader` mit den letzten fünf gespeicherten Versionen.

Die Übertragung bestätigt eine konkrete Laufkennung und Speicherversion; ein älterer Beleg löscht keine neueren Ergebnisse. Serverdaten liegen in `bob_android_read_runs`, getrennt von Marktpreisen, Produktfreigaben und Simulationseingaben. Gelesene Bildschirmwerte bleiben ungeprüfte Beobachtungen. Ein gelesener Kurs ist keine Order oder Ausführung.

Die Navigation nutzt sichtbare Accessibility-Texte, Suchfelder und exakte ISIN-Treffer. Unzugängliche oder mehrdeutige Oberflächen werden mit einem Grund protokolliert; Bob errät keine Bildschirmkoordinaten. Login- und Orderansichten stoppen den Lauf. Ein realer Samsung-/DEGIRO-Gesamtlauf muss nach Installation auf dem Gerät geprüft werden; CI ersetzt diesen Gerätetest nicht.

## Vereinfachter Einstieg und automatische Diagnose

Der Hauptknopf zeigt die aktuell nötige Aktion: Dienst einschalten, Morgenliste starten, zur laufenden DEGIRO-Prüfung zurückkehren oder ein vorhandenes Protokoll übertragen. Einzelprüfungen und technische Daten liegen unter **Weitere Möglichkeiten und technische Diagnose**. Die Statusanzeige unterscheidet gelesene Produkte von bloß gespeicherten Fehlern.

Bei aktivierter automatischer Rückgabe werden auch Abbrüche übertragen. Eine Bildschirmsperre wird respektiert; der Browser wird erst nach dem Entsperren geöffnet. Pro gespeicherter Version erfolgt höchstens ein automatischer Öffnungsversuch. Nach Dienst-/App-Unterbrechung wird die offene Diagnose beim nächsten Öffnen von Bob Handy angeboten beziehungsweise automatisch übertragen. Ein bewusster STOPP schaltet das Lesen und automatische Öffnen aus. Manuelle Übertragung bleibt möglich.

Dies ist Diagnosezugriff auf übertragene Bob-Protokolle, kein Fernzugriff auf das Samsung, keine allgemeine Bildschirmfreigabe und keine Konto- oder Ordersteuerung.

## Lokale OCR zuerst – ohne Oracle oder neuen Cloudanbieter (11.11.2026)

Dieser Ablauf nutzt **bereits implementierten produktiven Code**:

1. DEGIRO-Accessibility-Texte werden vor und nach dem genehmigten
   Fenster-Screenshot verglichen. Nur vollständige, identische Produktzeilen
   werden als `appText` an den vorhandenen privaten Server übertragen.
2. Wo der App-Text unvollständig ist, versucht **Bob Handy** die
   Offline-Texterkennung mit dem in der signierten APK enthaltenen Google-ML-Kit.
   Zwei unterschiedlich skalierte echte Bildlesungen und ggf. strikt auf
   Produkte begrenzte Region-Lesungen sind nötig. Erst akzeptierte
   `localOcr`-Paare werden übertragen.
3. Auf dem Server bereitet `handset_list_worker.process` zuerst diese
   akzeptierten `appText`- und `localOcr`-Anhänge auf. Nur Bilder,
   **für die daraus kein vollständiger akzeptierter Bildpass entsteht**,
   dürfen in den bestehenden RAM-überwachten lokalen RapidOCR-Prozess fallen.
   Der Bilder-Originalnachweis bleibt im privaten Tagesbatch enthalten;
   bei Speicherknappheit wird der OCR-Versuch begrenzt verschoben.
4. Die abschließende Prüfung fordert weiterhin 10 eindeutige Produkte,
   übereinstimmende Original-Felder/ISIN und bestehende Handelsbarrieren.
   **Weder** Smartphone-Lesung noch Server-Fallback genehmigen eine Order.
   Keine Werte werden aus unterschiedlichen Bildern oder falschen Zeiten
   zu einem angeblich originalen Einzelkurs zusammengefügt.

Neue rein numerische Provenienzfelder im **erfolgreichen privaten**
Importbeleg: `recognitionRoute.appTextImages`,
`phoneMlKitImages`, `serverOcrFallbackImages`,
`missingPhoneReadingImages`, `rejectedPhoneReadingImages`.
Diese zeigen, ob ein tatsächlich importierter Batch ganz ohne
serverseitige optische Erkennung auskam. Keine ISIN, Screenshots,
Kontowerte oder Bildkoordinaten werden in den Zählern gespeichert.
Ältere Belege ohne diese Felder bleiben gültig.

**Oracle nicht erforderlich.** Das nicht aktivierte
[Oracle-Always-Free-Experiment #1474](https://github.com/ichrob/gold-dashboard1/pull/1474)
bleibt ein gesonderter Entwurf; diese Änderung erstellt keine VM,
keinen Cloud-Dienst, keine neuen Secrets, keine Zahlungspflicht und
keinen Remote-OCR-Bildversand. Der bestehende 505-MiB-OCR-Grenzwächter
und die 200-MiB-Startreserve werden nicht aufgeweicht.

Die gespeicherte Samsung-Lesediagnose enthält bereits den technischen
Nachweis von drei Listenscreens mit zwei App-Text- und einem lokalen
ML-Kit-Anhang. Das ist **kein** Nachweis, dass alle zehn Produkte
erfolgreich importiert wurden. Die tatsächliche Ende-zu-Ende-Prüfung
auf der installierten signierten APK und in DEGIRO bleibt ein
eigenständiges Abnahmekriterium.

## Fortsetzen nach bestätigter Übertragung

Der letzte aktuelle Lesestand wird lokal unter einem separaten Checkpoint
atomar mit jeder Berichtsversion gespeichert. Dieser einzelne Checkpoint ist
kein Upload-Kandidat. Die Bestätigung eines aktuellen Uploads entfernt nur den
Uploadauftrag; sie erhält auch bei alten, noch nicht migrierten Berichten den
Fortsetzungsstand. Bestätigungen älterer Archive ändern ihn nicht.

„Unterbrochenen Listenlauf fortsetzen“ und der vorhandene automatische
Wiederaufnahmeversuch verwenden ausschließlich den aktuellen Lauf oder diesen
Checkpoint. Sie wählen niemals einen alten zurückgestellten Upload. Vor einem
Schreibvorgang gelten weiterhin Listenalter, offene Produkte, Versuchsgrenzen
und die bestehenden Anmelde-/Leseschutzprüfungen. Ein neuer Leselauf ersetzt den
einzelnen Checkpoint; Originalberichte in der Uploadwarteschlange bleiben erhalten.

Für die Geräteabnahme einen Leselauf unterbrechen, dessen Upload bestätigen
lassen, Bob Handy neu öffnen und „Fortsetzen“ wählen. Bereits vollständig
bearbeitete Produkte dürfen nicht erneut gelesen werden; die Berichtsversion
muss steigen und die nächste bestätigte Übertragung zum selben Lauf gehören.
Die Tests ändern keine Echtgeldorders oder Ordermaskenberechtigungen.
Bereits vor diesem Update bestätigte und lokal entfernte Läufe werden dadurch
nicht nachträglich wiederhergestellt. Dann ist ein neuer Leselauf erforderlich.


## Samsung-Sperrfortsetzung bei einmaliger Einstiegskurs-Nachlesung (16.11.2026)

Bob überwacht Gold und virtuelle Studien weiterhin **auf dem Server**; dazu wird
keine aktiv entsperrte DEGIRO-App benötigt. **Direkte App-Bedienung** dagegen
verlangt einen sichtbaren, vom Besitzer freigegebenen und unter Android
entsperrten DEGIRO-Bildschirm. Es gibt keine dauerhafte Hintergrund-Ordersteuerung.

Der bestehende Knopf **„Einstiegskurs automatisch nachlesen · 15 Minuten“**
bietet jetzt eine **standardmässig ausgeschaltete** Zusatzwahl:
„Entsperr-Fortsetzung erlauben“. Nach ausdrücklicher Auswahl versucht Bob,
den bereits entsperrten Bildschirm während der Sitzung gedimmt eingeschaltet
zu halten. Die bestehende 15-Minuten-Frist wird nicht verlängert.

Wenn der Besitzer das Samsung trotzdem sperrt, gilt:
- Eine gerade laufende Produktlesung wird beendet, damit keine halb gelesenen
  Daten als fertig gelten. Sonstige normale Fernlese-/Einstellungs-Sitzungen
  werden wie bisher sofort beendet.
- **Nur** die noch wartende, ausdrücklich freigegebene Einstiegskurs-Bereitschaft
  darf ohne Bildschirmzugriff mit Status `WAITING_FOR_UNLOCK` pausieren.
  Bob liefert währenddessen keine DEGIRO-Klick- oder Lesebefehle aus.
- Erst nachdem Android `isInteractive && !isKeyguardLocked &&
  !isDeviceLocked` bestätigt und die DEGIRO-App tatsächlich im Vordergrund
  sichtbar ist, darf die **gleiche** noch gültige Sitzung fortgesetzt werden.
  Die App versucht DEGIRO einmal erneut zu öffnen. Android kann einen
  Hintergrund-App-Start verhindern; dann bleibt die Sitzung wartend.
- STOPP, Sicherheitsdialoge, aktive Sperre und Ablauf der maximalen
  15 Minuten brechen ab. Keine Android-PIN- oder Biometrieautomatisierung,
  keine Wiederverwendung eines bereits abgelaufenen Fernkommandos, keine
  Brokerorders. Eine DEGIRO-Anmeldung muss weiterhin legitim möglich sein.

Das ist **kein** Aufheben der Samsung-Gerätesperre und **kein** 24/7-Brokerzugang.
Samsung „Extend Unlock“ kann ein Gerät nach einer manuellen Entsperrung unter
bestimmten vertrauenswürdigen Bedingungen länger entsperrt halten; es ist
keine App-Berechtigung zum Entfernen einer aktiven sicheren Sperre.
Eine vollständig sperrfreie Bildschirmkonfiguration wird wegen der
Finanz-/Broker-App auf demselben Gerät nicht empfohlen. Die zuverlässige
Wiederaufnahme muss auf dem konkreten Samsung mit der signierten App und
One-UI-/Android-Version überprüft werden. Auch abgeschlossene DEGIRO-
Ablesungen sind keine verifizierten ausführbaren Broker-Kurse.


## Einstiegskurs-Bereitschaft: bestehende lokale DEGIRO-PIN benutzen (16.11.)

Die getrennte Schaltfläche **„Einstiegskurs automatisch nachlesen ·
15 Minuten“** verwendet bei einer bereits eingerichteten PIN nun denselben
einmaligen `LocalPinVault`- und `PinReadinessProbe`-Anmeldeweg wie der
vollständige Gold-Produkteinleser. Die PIN verlässt das Samsung nie und wird
nur verwendet, nachdem der Besitzer diesen lokalen Readiness-Lauf gestartet,
das Gerät regulär entsperrt und der lokale Tastaturtest bestätigt ist.

Erst mit `LOCAL_PIN_HOME_VISIBLE` (stabile, bestätigte DEGIRO-Marktseite)
wird eine **neue, ausschließlich lesende** `entry_read`-Session für maximal
15 Minuten angelegt. Es startet weder die vollständige Goldsuche noch ein
Konto-/Orderlauf. Bei `PROTECTED_LOGIN`, abgebrochener/ungültiger PIN,
nicht bestätigter Marktseite oder mehr als 65 Sekunden seit Start bleibt
der Anmeldeversuch ohne Fern-Lesesitzung. Es gibt keinen zweiten PIN-
Versuch, keine Übernahme von Kontodaten und keine Geräte-PIN-Automatik.

Bei Geräten **ohne** lokale PIN bleibt das bisherige Verhalten erhalten:
DEGIRO muss vor Start bereits angemeldet sein. Die vorherige Sperr-
Fortsetzung bleibt nur bei lokal aktivierter Option wirksam; beim
gesperrten Samsung kein DEGIRO-Klick, keine erneute Anmeldung und kein
Aufheben der Android-Gerätesperre. Die erfolgreiche tatsächliche DEGIRO-
Anmeldung und Nachlesung sind auf einem echten Samsung mit der
signierten aktuellen Version separat zu prüfen.


## Sofortiger Navigationstest der Einstiegskurs-Nachlesung (16.11.2026)

Die normale **„Einstiegskurs automatisch nachlesen · 15 Minuten“**
bleibt eine echte Wartesitzung: Bis zu einem geeigneten, mit der aktuellen
Original-Goldliste abgeglichenen Signal werden dort absichtlich **keine**
DEGIRO-Suchfelder oder Produktseiten angetippt. Die sichtbare, bereits
angemeldete Marktseite ohne Klicks ist während `WAITING_FOR_SIGNAL`
deshalb kein Beweis für eine defekte Navigationsfunktion.

Der neue Knopf **„Einstiegskurs-Navigation sofort testen · ohne Signal“**
ermöglicht einen sofortigen echten Samsung-Praxistest mit genau **einer
vom Besitzer gewählten ISIN**. Er verwendet denselben begrenzten,
erprobten `MorningReadRun`-, `ProductReadRequest`-,
`MorningReadPolicy.detailDecision`- und
`ProductPageReader`-Ablauf wie die signalgetriggerte Ein-ISIN-Lesung:

- Die ISIN muss in der datierten, höchstens 14 Stunden alten,
  lokal gespeicherten Goldliste enthalten sein. Der authentifizierte
  Server-`listStatus`-Plan bestätigt den ursprünglichen Handy-Eigentümer,
  den synchronisierten Listennachweis und einen nicht beendeten Eintrag.
- Der vorhandene lokale, einmalige DEGIRO-PIN-/Marktseiten-Handoff
  wird nach ausdrücklicher Auswahl weiterbenutzt. Eine noch wartende
  Einstiegskurs-Sitzung wird **beendet**, bevor eine getrennte
  Produktlesesitzung beginnt; unterschiedliche Sitzungsrechte werden
  nicht kombiniert.
- Innerhalb des bereits vorhandenen zugelassenen DEGIRO-Fensters
  darf Bob nach wiederholter, stabiler Erkennung das Suchfeld antippen,
  genau die ausgewählte ISIN eingeben, das passende Produkt anklicken,
  dessen sichtbare Informationen scrollend lesen und kontrolliert
  zurückkehren. Unbekannte Ansichten, falsche ISIN, andere Apps,
  Order-/Passwortseiten, Sperrbildschirm oder Eigentümereingriffe
  beenden die Prüfung unverändert.
- Das Ergebnis kommt als **echte, als Research-Only behandelte
  Android-Beobachtung** über den normalen, authentifizierten
  Detailtransfer zurück. Die Funktion erzeugt **kein** künstliches
  Handelssignal, keine historische Signalentscheidung, keinen virtuellen
  Einstieg, keine Echtgeldorder und keine behauptete Broker-Freigabe.

Das gleichzeitig vorhandene separate Python-Szenario
`test_handset_entry_synthetic_signal.py` prüft bereits die reine
Server-Signalkette ohne Produktivwrites. Ein grüner Emulator oder
synthetischer Server-Test **ersetzt nicht** die echte Samsung-Abnahme
des Suchfelds, ISIN-Eingabe, Seitenlesens und Rückwegs. Während
des physischen Tests das Samsung **entsperrt** lassen.


## Verlustfreie lokale Verdichtung alter bestätigter Goldlisten (15.12.2026)

Bob Handy prüft beim Öffnen der App bzw. bei ruhender Leseansicht ältere
bestätigte lokale Original-JSON-Dateien. Die neuesten drei bestätigten
Listen bleiben unkomprimiert; ausstehende, abgelehnte, doppelte/Legacy-
Aufnahmen und Checkpoints werden nicht verändert. Die Arbeit ist auf eine
kurze, niedrig priorisierte lokale Ausführung beschränkt und bricht bei
einem neuen Leselauf möglichst früh ab.

Eine ältere bestätigte Datei wird nur dann durch ihr kleineres privates
GZIP-Archiv ersetzt, wenn dieses vollständig geschrieben, synchronisiert,
aus dem endgültigen Dateipfad wieder gelesen und bis EOF bytegenau mit dem
Original verglichen wurde. Ein vorhandenes abweichendes/defektes Archiv,
ein Abbruch oder fehlender Speicher lässt die Originaldatei unverändert.
Das Archiv enthält die vollständigen ursprünglichen JSON-Bytes und kann
durch GZIP-Dekompression wiederhergestellt werden. Es bleiben keine
bewusst verworfenen Bild- oder Textbestandteile zurück.

Die Anzeige unterscheidet lokale komprimierte Archive und weiterhin
ausstehende **unabhängige externe** Wiederherstellungsnachweise. Die
lokale Verdichtung ist kein externes Backup und gibt niemals die
endgültige Entfernung des komprimierten Originals frei. Keine neue
Netzwerkverbindung, keine Render-/Cloud-Schreiblast, kein Termux, keine
Änderung der Server-Produktliste, der Simulationen oder der Detailprotokolle.
Die Geräteabnahme erfordert eine signierte APK und den tatsächlichen
Wiederherstellungs-/Speicherstatus auf dem Samsung.


**Abgrenzung:** Der frühere Name `morning-list-received-*` konnte auch für
endgültig abgelehnte oder überholte Aufnahmen entstehen. Er allein ist kein
Bestätigungsnachweis. Nur exakt batchgebundene `synced`-Quittungen mit zehn
Produkten erzeugen zukünftig `morning-list-confirmed-*`. Ablehnungen und
`superseded` bleiben getrennt. Historische received-Originale und bereits
bytegenau komprimierte GZIP-Archive werden nicht gelöscht, umbenannt oder weiter
komprimiert, solange der ursprüngliche Bestätigungsnachweis fehlt. Die neuesten
drei explizit bestätigten Listen (inklusive Zeitstempel-Gleichständen) bleiben
immer geschützt; bei unklaren Zeitstempeln wird nicht komprimiert. Eine
Kollision mit einer historischen Version desselben Batchs bleibt separat
lokal gespeichert. Anzeige: getrennte Anzahl historischer und neuer
Bestätigungsfälle; kein neuer Telemetrie-Feldversand an den bestehenden
strikt validierenden Empfänger. Lokale Anzeige ist kein entfernt beobachteter
Wiederherstellungsnachweis. Externer Restore und Löschung bleiben gesperrt.
