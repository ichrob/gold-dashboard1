# Vollständiges lokales Prüfpaket für Bob

`bob_review_bundle.py` stellt die bisher getrennten Hilfsfunktionen aus #2504
über einen ausführbaren lokalen Befehl bereit. Das Paket enthält alle geänderten
Textdateien vor und nach der Änderung, ihre Git-Objekte und Dateimodi, beide
Wurzelbäume sowie sämtliche verlustfrei aufgeteilten Patches. Ein SHA256 bindet
das gesamte Paket; das vorhandene Teilmanifest bindet zusätzlich jeden Patchteil.

## Ein Paket erstellen

Benötigt werden Python 3, Git, ein vorhandener Klon von
`ichrob/gold-dashboard1` und die unveränderte JSON-Antwort des GitHub-Endpunkts
`GET /repos/ichrob/gold-dashboard1/pulls/PR_NUMMER`. Die Antwort muss vom
verbundenen, separat geprüften GitHub-Zugang stammen. Im Folgenden heißt diese
lokale Datei `pr.json`. Der PR muss offen und prüfbereit sein; sein aktueller
Main-Stand muss im Head enthalten sein. Beide exakten Commit-Objekte müssen im
lokalen Klon vorliegen.

```sh
python bob_review_bundle.py --pr-json pr.json --repository . --output review-bundle.json
```

Der Befehl führt keine Netzabfragen aus und startet keinen Modellaufruf.
Er liest ausschließlich Git-Objekte, weder den ausgecheckten Programmcode noch
uncommittete Dateien. Er führt keine PR-Programme, Git-Hooks, Textkonverter oder
externen Diff-Befehle aus. Das vorhandene Ausgabefile wird nicht überschrieben;
ein neues wird mit Dateirechten `0600` angelegt.

Fehlende Dateien, widersprüchliche PR-Zeilensummen, nicht integrierte Basis,
Binärdateien, Symlinks, Submodule, reine Modusänderungen ohne Textpatch,
Datenschutztreffer oder überschrittene Grenzen beenden den Befehl mit Exitcode 1.
Es wird kein Teilpaket als vollständig ausgegeben. Die bestehenden Grenzen
bleiben 50 Dateien, 32 Patchteile und 4000 Zeichen je Teil. Vollständige
Dateiinhalte sind zusätzlich auf 200 kB je Blob und 2 MB insgesamt begrenzt.
Datenschutzprüfung und Formatliste können konservativ ablehnen. Ihre Ablehnung
ist kein Grund, Dateien aus der Prüfung wegzulassen.

## Was damit belegt ist

Ein erfolgreich erstelltes Paket bindet die vollständige lokale Änderung an
die angegebenen Head-/Basis-Commits. Dateiinventar und Zeilensummen stimmen mit
dem gelieferten PR-Snapshot überein. Modusänderungen zusammen mit Textänderungen
sind sichtbar. Gelöschte und neue Dateien haben jeweils genau eine vorhandene
Seite. Unveränderte Abhängigkeiten können bei der Gesamtprüfung gezielt aus
dem gebundenen Wurzelbaum gelesen werden; sie werden nicht automatisch als
geprüft gezählt.

Die vorhandene Funktion `review_receipts.verify` prüft getrennt die exakten
Patchteilquittungen. Auch vollständige Quittungen ersetzen weder die Prüfung
der gesamten Dateien und ihrer Zusammenhänge noch die unabhängige Beurteilung.

## Verbleibende Freigabegates

Die lokale Datei `pr.json` beweist ihre Herkunft nicht selbst. Nach dem Sammeln
müssen Head, aktuelle Main-Basis und CI noch einmal über den verbundenen
GitHub-Zugang nachgelesen werden. `review_ci_gate.verify_ci` erwartet ein
vollständiges vertrauenswürdiges Lauf-Inventar mit aktuellen Attempts und
exakter PR-/Workflow-/Head-/Basisbindung. Ein neuerer fehlgeschlagener oder
noch laufender Versuch sperrt einen älteren grünen Nachweis.

Das Paket meldet deshalb ausdrücklich `snapshot_authenticated=false`,
`ci_checked=false`, `reviewer_identity_verified=false` und `approval=false`.
Es authentifiziert keinen Prüfer und erteilt kein GitHub-APPROVE. Die getrennte,
vom Repository-Regelsatz gezählte Prüferidentität sowie ihre isolierte
Schlüsselkontrolle bleiben unter #1497 erforderlich. Kein App-Schlüssel oder
ChatGPT-Zugang gehört in diesen Entwicklerpfad. Bestehende Review-Workflows,
Rechte und Repository-Schutzregeln werden durch das Werkzeug nicht verändert.

## Gezielte Prüfung

```sh
python -m unittest test_review_coverage test_review_receipts test_review_ci_gate test_bob_review_bundle -v
```

Die Git-Integrationstests verwenden eigene temporäre Repositories. Sie prüfen
unter anderem vollständige Vorher-/Nachher-Inhalte, gelöschte Dateien,
ausführbare Modi, ignorierte Arbeitskopien, unvollständige Inventare,
Datenschutztreffer außerhalb des Patches, Symlinks und den echten CLI-Aufruf.
