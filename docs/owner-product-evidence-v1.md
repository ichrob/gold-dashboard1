# Produktnachweise in der Sperrenverwaltung: Vertrag v1

Dieser Vertrag ergänzt die vorhandene Besitzerübersicht aus #2216. Er überträgt
einen datierten, anonymen Produktprüfstand und die tatsächlich verwendeten
Zeitgrenzen. Er enthält keine Handelsfreigabe und keine neue einstellbare Regel.
Die Cloudflare-Simulationen sind ein eigener, noch nicht angebundener Bereich.

## Bestehender Transport

Der zusätzliche Schlüssel `ownerProductEvidence` gehört zum bereits vorhandenen,
erfolgreichen Snapshot-ACK von `POST /api/android-diagnostics/report`. Es gibt
keinen zusätzlichen Abruf, Zeitplan oder Datenbankzugriff für diese Erweiterung.
Die Projektion darf höchstens **3.072 UTF-8-Bytes** belegen; die bisherige Grenze
des gesamten Android-ACK bleibt **8.192 Bytes**.

Das Handy übernimmt den Inhalt ausschließlich nach einem passenden erfolgreichen
ACK mit `ok=true`, `saved=true`, derselben `reportId`, unveränderter Kopplung und
noch passender Outbox. Der bestehende einmalige PIN-Diagnosefähigkeitsnachweis
bleibt unverändert. Eine fehlende oder ungültige Projektion in einem gültigen ACK
darf keinen früheren Prüfstand still als aktuelle Antwort weiterverwenden.

## Felder

Alle Objekte haben ausschließlich die angegebenen Felder. Zusätzliche Felder,
unbekannte Versionen oder Codes sowie falsche JSON-Typen werden abgewiesen.

| Feld | Inhalt und Grenze |
|---|---|
| `schemaVersion` | Ganze Zahl `1` |
| `source` | Genau `degiro-product-audit` |
| `readOnly` | Genau `true` |
| `tradeApproved` | Genau `false` |
| `limits` | Objekt mit genau `quoteMaxAgeMs`, `barrierMaxAgeMs`, `reportMaxAgeMs` |
| `observation` | Objekt mit genau `state`, `reason`, `auditAt`, `listAt`, `total`, `blocked`, `codes` |

Die drei Grenzen sind echte JSON-Integer zwischen 1 und 86.400.000 Millisekunden.
Sie stammen aus `QUOTE_MAX_MS`, `BARRIER_MAX_MS` und `REPORT_MAX_MS` in
`degiro_product_audit.py`; zum Einführungsstand sind das 90.000, 28.800.000 und
180.000 Millisekunden. Zeichenfolgen, Gleitkommazahlen und boolesche Werte sind
kein Ersatz für diese Integer. Fehlende Daten erzeugen keine erfundenen
Server-Standardwerte auf dem Handy.

### Datierter beobachteter Prüfstand

Bei `state="observed"` ist `reason=null`. Beide Originalzeiten sind vorhanden.
`total` liegt als Integer zwischen 1 und 12; `blocked` zwischen 0 und `total`.
`blocked` zählt Produkte mit mindestens einem normalisierten fehlenden Nachweis.
Es ist weder die Anzahl der einzelnen Gründe noch eine Anzahl erlaubter Orders.

`codes` enthält höchstens 21 eindeutige Objekte mit genau `code` und `count`.
Die Codes stammen aus der geschlossenen ursprünglichen `CODES`-Liste; `count`
ist ein Integer zwischen 1 und `blocked`. Die Liste ist genau dann leer, wenn
`blocked=0`. Anderenfalls gilt `max(count) <= blocked <= sum(count)`, da ein
Produkt mehrere Gründe haben kann. Unbekannte Gründe werden nicht weggelassen,
um einen scheinbar vollständigen Stand zu erzeugen.

### Nicht verfügbarer Prüfstand

Bei `state="unavailable"` sind `total` und `blocked` jeweils `null`, `codes` ist
leer. `reason` ist genau einer der folgenden Werte:

- `not-observed`
- `audit-unavailable`
- `generation-mismatch`
- `generation-changed`
- `invalid-evidence`
- `source-stale`
- `source-future`

Bekannte syntaktisch gültige Originalzeiten dürfen erhalten bleiben; ansonsten
sind sie `null`. Eine einmal als unverfügbar übermittelte Beobachtung wird nicht
durch die Anzeige wieder zu einer bestätigten Beobachtung befördert.

## Bedeutung der Zeiten

`auditAt` ist das ursprüngliche `lastCheckedAt` des gespeicherten Audits,
`listAt` das ursprüngliche `listUploadedAt`. Beide sind unveränderte
RFC-3339-Zeichenfolgen mit Sekunden, großem `T`, großem `Z` oder explizitem
Zeitzonenoffset sowie höchstens neun optionalen Nachkommastellen und 40
ASCII-Bytes. Weder lokale
Empfangszeit noch aktuelle Serverzeit ersetzen eine dieser Quellenzeiten.
**Die Auditzeit ist keine Geld-, Brief-, Hebel- oder sonstige Kursquellzeit.**

Die bestehende Audit-Altersgrenze ist einschließlich: Bei genau
`reportMaxAgeMs` ist der Stand noch innerhalb der Grenze; erst bei größerem Alter
wird er unverfügbar. Zukünftige Quellenzeiten sind ebenfalls unverfügbar. Das
Handy berücksichtigt die Alterung eines gespeicherten Standes auch ohne weiteren
Netzabruf; ein früherer erfolgreicher Empfang macht ihn nicht dauerhaft aktuell.

## Quellen, Transaktionen und Reihenfolge

Die kleine Prozessprojektion entsteht ausschließlich aus bereits regulär
gelesenen und gespeicherten Audits im Push-Prozess. Die Produktliste muss
übereinstimmen. Die vorhandene reine Kompatibilitätsansicht normalisiert frühere
Listenidentitäts-/Handelsplatzgründe; sie wird nicht als neue Produktpolitik
eingeführt. Vollständige Produktberichte, ISINs, Preise, URLs, Freitext und
Zugangsdaten werden nicht im neuen Cache gehalten oder übertragen.

Vor dem tatsächlichen Quellenread wird ein internes Epoch-Ticket genommen.
Nach erfolgreichen Produktlisten-Schreibtransaktionen wird der Cache
invalidiert. Eine ältere laufende Abfrage darf ihn danach nicht wieder füllen.
Bei zusammengefassten laufenden Reads veröffentlicht ausschließlich der
tatsächliche Loader nach Ende seines DB-Kontexts; ein späterer Mitleser erhält
kein neues Ticket für dasselbe alte Ergebnis.

Auch dieselbe Listenzeit kann nach einer Korrektur andere Inhalte bezeichnen.
PostgreSQLs `now()` bezeichnet den Transaktionsbeginn und beweist keine
Commit-Reihenfolge. Deshalb reicht die vorhandene `synced_at`-Zeit allein nicht
als dauerhafte Zuordnung. Eine private versionierte Bindung des kanonischen
Original-Feed-Inhalts wird gemeinsam mit dem Audit im bestehenden Audit-JSON
gespeichert. Sie entsteht vor dynamischen Zusatzannotationen, enthält keine
aktuelle Empfangszeit und bleibt für unveränderte Eingaben stabil. Die vorhandene
Dedup-Prüfung berücksichtigt die Bindung; ein unveränderter Stand wird dadurch
nicht bei jedem Zyklus als großer JSON-Inhalt neu geschrieben.

Die Bindung wird stromweise berechnet. Eine vorgelagerte Prüfung begrenzt
die Diagnose auf 512 KiB kanonische JSON-Bytes, 20.000 JSON-Knoten und Tiefe 32.
Ein größerer oder ungültiger Altbestand erhält keine Diagnosebindung; seine
bisherige Produktprüfung und Speicherung werden dadurch nicht abgelehnt.

Diese interne Bindung gelangt weder in den bisherigen Produktbericht noch zum
Handy. Sie wird über einen kleinen getrennten Quellenkontext mit dem ohnehin
gelesenen Original-Feed verglichen. So darf ein Audit nach einem Neustart keine
andere Produktliste mit derselben Listenzeit bestätigen. Vorhandene Korrektur-
und Schreibzeiten sowie interne Invalidierungsgrenzen bleiben zusätzliche
Metadaten; sie werden niemals als Audit-/Listenzeit veröffentlicht. Ein Rollback
veröffentlicht keinen neuen Stand. Der Cache ist eine begrenzte datierte
Beobachtung und kein fortlaufender, global atomarer Blick auf alle DB-Schreiber.

Die ergänzende Metadatenverarbeitung ist von der normalen Produktprüfung,
Lernzuständen, Auftragsannahme und PIN-Fähigkeitsquittung getrennt. Ihr Ausfall
führt zu einer nicht verfügbaren Anzeige, nicht zu einer veränderten
Produktentscheidung. Es gibt keine zusätzliche Abfrage als Ersatz für einen
leeren oder veralteten Cache.

## Prüfung und Auslieferung

Die gemeinsame synthetische Wire-Fixture liegt in
`testdata/owner_product_evidence_v1.json`. Server- und Android-Prüfungen müssen
dieselben Fälle akzeptieren beziehungsweise ablehnen. Zusätzlich gehören
Authentifizierung, Outbox-/Kopplungswechsel, Grenzzeiten, Zeitrücksprung,
Listenwechsel, Korrektur bei gleicher Listenzeit, Rollback, Neustart und verspätete
gemeinsam genutzte Read-Ergebnisse zur Abnahme. Die signierte APK und der
Serverstand werden nach bestandener CI getrennt veröffentlicht und geprüft;
eine tatsächliche Samsung-Bedienabnahme bleibt ein eigener Beleg.
