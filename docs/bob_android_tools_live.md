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

Quellcode-Kandidat: noch nicht gebaut, originalsigniert oder auf dem Gerät verifiziert. Keine Render-/Termux-Änderungen.
