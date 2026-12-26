# Android-Werkzeuge in Bob Handy (Produktivgerät)

In Bob Handy: Entwickler → Android-Werkzeuge. Diese lokale Ansicht erkennt die drei fest benannten optionalen Apps und meldet, ob Android deren Bedienungshilfe als aktiviert meldet. Der Status wird beim Öffnen und Zurückkehren neu gelesen. Die Schaltflächen öffnen ausschliesslich die normale App-Oberfläche oder eine feste offizielle Store-/Hilfeseite auf ausdrücklichen Druck. Es werden keine Drittanbieter-Apps eingebettet oder automatisch installiert, keine Flows gestartet, keine Rechte erteilt und keine Kontodaten übertragen.

- Automate: https://play.google.com/store/apps/details?id=com.llamalab.automate
- AutoInput: https://play.google.com/store/apps/details?id=com.joaomgcd.autoinput
- Voice Access: https://play.google.com/store/apps/details?id=com.google.android.apps.accessibility.voiceaccess
- Appium: https://appium.io/docs/en/latest/

Appium ist ein externes Entwicklerwerkzeug, kein Android-App-Plugin. Auf einem eigenen Entwicklungsrechner eine kompatible Appium-Version und den UiAutomator2-Treiber installieren; keine Cloud-Infrastruktur. Server nur an 127.0.0.1:4723 binden, keine Remote-Freigabe. Der Nutzer verbindet sein eigenes USB-Gerät, autorisiert Android-Debugging und öffnet selbst die Android-Werkzeuge in der installierten, aktualisierten stabilen Bob-Handy-App. Dann mit Python 3 aus dem Repository ausführen:

    python3 scripts/bob_appium_local_tool_diagnostic.py --device <eigene-USB-Geraete-ID>

Das Skript prüft nur feste Bob-Markierungen; es bricht bei abweichender Vordergrund-App/Aktivität ab. Kein Neustart, keine Reset-Anforderung, kein Klick, keine Texteingabe, kein Screenshot und keine DEGIRO-Interaktion. Appium kann auf dem angeschlossenen Gerät eigene Treiber-/Hilfs-Apps installieren; erst nach eigener Prüfung und Zustimmung anschliessen. Danach USB-Debugging bei Nichtgebrauch ausschalten. Nur den eigenen Entwicklungsrechner verwenden. Auch Appium-Logs lokal halten.

Die Diagnose ist eine echte Geräteprüfung, keine Simulation. Installiert bzw. aktiviert bedeutet nicht, dass ein Dienst erfolgreich zusammenarbeitet. Die Drittanbieter-Automatisierung von Echtgeldorders ist nicht Bestandteil der Integration. Die bestehende Freigabe-/Orderlogik bleibt unverändert. DEGIRO unterstützt keine automatisierten Trades bzw. Drittanbieter-Automatisierung: https://www.degiro.ch/helpdesk/de/handelsplattform/verwendung-der-handelsplattform/kann-ich-mit-degiro-automatisierte-trades-oder



## Lokaldiagnose ohne Entwicklungsrechner

Bob Handy → Entwickler → Android-Werkzeuge. Kein Appium-Server, Android-Debugging, Root, Render oder Termux für die lokale Bob-Prüfung nötig. Die vorhandene externe Appium-Prüfung bleibt optional und separat.

- Drei fest definierte Apps: Paketstatus beim Öffnen, Zurückkehren und alle 15 Sekunden ausschliesslich bei geöffneter/aktiver Werkzeugansicht. Keine Hintergrundüberwachung. Status "unbekannt" bleibt offen. Keine fremden Dienste werden aktiviert oder gesteuert.
- Automatische Erstprüfung beim ersten Vordergrundstart jedes installierten Builds. Unsichere Erstprüfungen werden bei der nächsten Vordergrund-Statuslesung (in der offenen Ansicht alle 15 Sekunden) erneut bewertet; bei erfolgreicher Wiederholung wird BUILD_CHECK_RECOVERED einmal protokolliert. Separater Zeitstempel, Build und Vollständigkeit; das ist kein Nachweis einer erfolgreich bedienten Fremd-App.
- Analyse ausschliesslich des privaten View-Hierarchie-Wurzelelements der Bob-Werkzeugansicht, begrenzt auf 256 Elemente und Tiefe 16. 21 eindeutige IDs, darunter 14 feste Bedienelemente. Struktur OK erfordert alle 14 mit Beschriftung, aktiviertem Button und vorhandenem Listener, ohne zusätzliche anklickbare Elemente. Angezeigt werden auch im Ausschnitt sichtbare Elemente. Das ist kein Nachweis für die Ausführung der externen Aktionen. Es werden keine Texte oder Screenshots gesammelt. Keine Analyse einer Fremd-App.
- Automatische Strukturprüfung; die manuelle harmlose Bedienprobe bestätigt, dass ein Ereignis in Bob angekommen ist. Kein programmgesteuerter Klick in der produktiven App. Die Quelle eines empfangenen Ereignisses kann nicht zuverlässig bestimmt werden. Installiert/aktiviert bedeutet nicht erfolgreich ausgeführte Automate- oder AutoInput-Abläufe.
- Privates, begrenztes lokales Protokoll (24 feste Ereigniscodes, Build, Zeit). Keine willkürlichen Fehlermeldungen, Konto- oder Orderdaten. Statuswechsel werden protokolliert, nicht jeder Prüfintervall.
- Zusammenfassenden Bericht anzeigen oder auf ausdrücklichen Druck per Android-Teilen-Dialog an ein selbst gewähltes Ziel übergeben. Kein automatischer Upload, keine neuen Berechtigungen, keine neue Serveranbindung. Der Bericht ist lokaler Befund und kein authentifizierter Fernnachweis.
- CI: reine Status-/Protokoll-Unit-Tests und echte Android-Instrumentierung der lokalen Bob-Ansicht; nur die harmlosen Bob-Knöpfe für Statusaktualisierung und Bedienprobe werden im Instrumentierungstest ausgelöst. Fremd-App- oder Link-Starts sind ausgeschlossen. Keine DEGIRO-Interaktion; die Originalsignatur bleibt der bestehenden Stable-Release-Pipeline vorbehalten.

## Erweiterung: lokale Bob-Testwerkstatt

Die Taste **Bob-Testwerkstatt prüfen** führt einen sofortigen Test durch. Automatisch läuft
die Werkstatt beim Öffnen der eigenen Ansicht und danach frühestens alle 60 Sekunden,
solange die Activity aktiv und angehängt ist. Der vorhandene 15-Sekunden-Statusabruf
bleibt erhalten. Kein Alarm, kein Worker, kein Dienst und keine Abfrage im Hintergrund.
Ein bei der nächsten Öffnung erkannter anderer Build löst eine neue Prüfung aus; ein
Ergebnis eines alten Builds gilt nicht als Abnahme des neuen Builds.

Der zehnteilige Nachweis umfasst die reale Struktur der eigenen Ansicht, feste Buttons,
Build und Statusfelder, lokale Journal-Lesbarkeit sowie synthetische Formulareingabe,
Listener und Rücksetzung in getrennten, nicht sichtbaren Android-Widgets. Die Werkstatt
betätigt **nicht** die produktive Bob-Bedienprobe, die externen Tool-Schaltflächen oder
andere Apps. Sie erhöht den echten Ereigniszähler nicht. Der feste Testwert ist
BOB-TEST-417 und enthält keine persönlichen Informationen. Der Bericht kennzeichnet
synthetische Tests ausdrücklich.

Bei einem fehlerhaften Durchlauf wird höchstens einmal frisch geprüft. PASS, FAIL und
RECOVERED unterscheiden Erfolg, fortbestehenden Fehler und Erfolg nach Fehler; die
betroffenen Prüfungen und Versuche sind sichtbar. Ein einziges begrenztes Ergebnis wird
privat und buildbezogen gespeichert; ein Speicherfehler wird angezeigt. Der bestehende
Diagnosebericht enthält zusätzlich BOB-LOKALTEST/1; der Nutzer kann ihn anzeigen und
persönlich über Android teilen oder in den bestehenden Chat kopieren. Es gibt keine
automatische Übertragung oder behauptete Empfangsbestätigung von Bob Owner.

Automate und AutoInput werden weiterhin ausschließlich extern, manuell gestartet und
separat auf der harmlosen eigenen Prüftaste geprüft. Ein PASS der Werkstatt ist kein
Nachweis eines externen Klicks, einer fremden App, eines Kontos oder eines Brokers.
Keine neuen Android-Berechtigungen, keine Bildschirmaufnahme, keine Hintergrundüberwachung,
keine Änderung von Handelsfunktionen und keine Netzwerkübermittlung.
