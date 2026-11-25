# Twelve Data Basic — manuelle, kostenlose Forschungsabfragen

Stand: 22.11.2026. **Opt-in / abgeschottet / keine Produktionsfreigabe.**

Der Twelve-Data-Support hat am 12.–13.11.2026 schriftlich bestätigt, dass das
kostenlose Basic-Konto **gelegentliche manuelle interne Non-Display-Evaluation**
von XAU/USD-Zeitreihen einschließlich 1min, 5min, 15min, 30min, 1h, 4h,
8h und 1day sowie EUR/CHF und CHF/EUR erlaubt. Ebenfalls bestätigt:
`/earliest_timestamp` für 1 Credit, lokale Indikatorberechnungen für
interne Evaluation und Aufbewahrung der Rohdaten nur während aktiven Zugangs.
Originaldaten sind spätestens 30 Tage nach Ende des Zugangs zu löschen.

**Nicht freigegeben auf Basic:** automatische periodische Serverjobs,
wiederholtes Backtesting, laufende Datensammlung, Anzeige von Rohdaten,
Charts oder daraus abgeleiteten Indikatoren im privaten Dashboard/Handy,
Verbreitung und Handelssignal-/Produktbewertung mit Twelve-Data-Zulieferung.
Dafür wird ein kostenpflichtiger Plan benötigt. Der Nutzer erlaubt kein
Abonnement oder Upgrade. Daher ist hier **keine** solche Integration aktiviert.

Die beiden neuen Dateien `twelve_data_basic_manual_research.py` und
`test_twelve_data_basic_manual_research.py` sind ausschließlich eine
manuell startbare Datenzugangs-Probe. Es gibt keinen Import in Bob-Server,
Android, Handel, Simulation, Push, Worker oder Cloud-Scheduler und keine
neue HTTP-Route. Die unveränderten Live-Datenquellen bleiben maßgeblich.

## Sicherheits- und Kostenbegrenzung

- Standardzustand **AUS**. Nur wenn `BOB_TWELVE_BASIC_MANUAL_ENABLED=1`
  und `BOB_TWELVE_ACCOUNT_EXCLUSIVE=1` *und* ein bereits vorhandener
  Basic-Schlüssel als `TWELVE_DATA_API_KEY` in der lokalen privaten
  Umgebung vorliegen, ist eine Anfrage überhaupt möglich.
- API-Schlüssel nur im `Authorization: apikey …`-Header; niemals in URL,
  GitHub, Logs, Ausgabe oder Chat. Weiterleitungen werden abgelehnt.
- Die SQLite-Datei muss dauerhaft, lokal privat (0600), auf einem nicht
  flüchtigen Dateisystem liegen; ausdrücklich kein /tmp oder Render-Ephemerals.
  Das Journal schützt nur die Prozesse, die **dieselbe** Datei verwenden.
  Vor Nutzung muss geklärt sein, dass sonst niemand denselben Basic-Key abruft.
- Ein einziger Netzaufruf pro Kommando, keine Retries und keine Schleifen.
  Jeder Versuch reserviert **vorsichtig 2 Credits**, maximal 4 reservierte
  Credits pro gleitender Minute und 12 pro UTC-Tag in *diesem* Journal.
  Das liegt weit unter den Basic-Accountgrenzen von 8/min und 800/UTC-Tag,
  ist aber **keine Garantie** bei anderen Client-Verbrauchern.
  Unbekannte Creditkosten über 2 führen zu einem Fehler; Gebühren/Upgrades
  werden niemals automatisch gebucht.
- Zulässige Instrumente: XAU/USD, EUR/CHF, CHF/EUR, EUR/USD, USD/CHF.
  Gekapselte historische Fenster; keine aktuellen oder ungeschlossenen Bars.
  Originalantworten werden mit Quelle und Parameterbezug separat gespeichert.
  Die Kommandoausgabe enthält nur Status, Zeilenzahl und kurzen Hash.
  Der Research-Status ist niemals Live-Preis, exekutierbarer Kurs oder Signal.
- Intraday-Parameter verwenden UTC. Der Provider akzeptiert ISO-Requestzeiten
  wie `2026-11-17T10:00:00`, liefert `values[].datetime` bei intraday
  aber als `2026-11-17 10:00:00`. Der Parser unterstützt beide Formen,
  ohne die ursprüngliche Antwort im Archiv umzuschreiben.
- `/earliest_timestamp` muss sowohl eine gültige `datetime` als auch
  den dokumentierten ganzzahligen `unix_time` enthalten; unvollständige
  Antworten sind kein Nachweis der Historienverfügbarkeit.
- Intraday-Parameter verwenden UTC. **Tageskerzen von XAU/USD folgen laut
  Twelve-Data-Support dem Kalendertag Australia/Sydney**, und Twelve Data
  ignoriert `timezone` bei 1day. Original-Tagesdaten bleiben unverändert;
  keine automatische Vermischung mit den UTC-Spot-/DEGIRO-Kerzen.

## Nur bei separat kontrollierter manueller Freigabe

Beispiel für eine *einmalige*, bereits geschlossene historische Testanfrage
(Private Archivdatei und Umgebungsvariablen zuvor selbst sicher einrichten):

```bash
python twelve_data_basic_manual_research.py --kind bars \
  --symbol XAU/USD --interval 1h \
  --start 2026-11-17T10:00:00 --end 2026-11-17T12:00:00 \
  --archive /private/persistent/twelve-basic-research.sqlite

python twelve_data_basic_manual_research.py --kind earliest \
  --symbol CHF/EUR --interval 4h \
  --archive /private/persistent/twelve-basic-research.sqlite
```

Der Code liefert keine Rohpreise an die App. Löschen des Accounts oder Ende
der Datenberechtigung erfordert eine aktive Prüfung und Löschung der
Originale aus diesem privaten Archiv innerhalb von 30 Tagen. Das passiert
**nicht automatisch**. Ohne sicheren persistenten Speicher oder bestätigte
Account-Exklusivität keine Ausführung.

Offline-Tests ohne Provider-Zugriff:
```bash
python -m unittest -v test_twelve_data_basic_manual_research.py
```

**Abnahme vor realem Test:** komplette CI grün, vorhandenes Basic-Konto
nachgewiesen, exklusive Kontonutzung, privates Archiv vorhanden. Danach
höchstens eine manuelle Testanfrage und Abgleich der tatsächlichen
Providerantwort inkl. Header `Api-Credits-Request`. Kein automatischer
Produktions-Rollout aus diesem PR.
