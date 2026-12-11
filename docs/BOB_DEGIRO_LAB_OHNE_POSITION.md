# DEGIRO-Feldtest ohne Position – ausschließlich Android-Labor

**Ziel:** Die echte DEGIRO-App auf dem Samsung hinsichtlich der Eingabe und des
Rücklesens von Stop-Loss und Stückzahl überprüfen, wenn der Besitzer keine Position hält.
Dies ist **keine** Order- oder Positionssimulation auf einem Börsenserver.

## Abgrenzung

- Nur eine **Debug/Labor-APK** zeigt „LABOR · fiktive Werte in DEGIRO-Felder eintragen · keine Order“.
- Der Besitzer wählt die ISIN eines tatsächlich in DEGIRO aufrufbaren, in EUR
  notierten Produkts aus. Stückzahl und Stoppreis sind bewusst fiktiv.
- Keine Behauptung, die ISIN oder Stückzahl gehörten zum Depot, und keine
  Umgehung der manuellen DEGIRO-Anmeldung.
- Nur lokal durch den Besitzer ausgelöst; Laufzeit höchstens 120 Sekunden im RAM.
- Der getrennte Laborsitzungstyp kann **nie** den Status „Order freigeben“
  erreichen. Sowohl `canAuthorize` als auch `authorizeSubmission` und
  `takeSubmissionAttempt` lehnen die gesamte Laborsitzung ab; beim erfolgreichen
  Rücklesen wird sie beendet.
- Zusätzlich klickt die Debug-APK nie auf `Order platzieren`;
  der normale Produktleser bleibt unverändert.
- Nicht in Release übernehmen. Kein tatsächlicher Verkauf oder Leerverkauf.
- Die reale DEGIRO-Oberfläche kann den Verkauf ohne Bestand verweigern oder
  Felder anders benennen. Dann stoppt Bob und meldet einen begründeten Fehler –
  **nicht** zu einer realen Order übergehen.

## Manueller Samsung-Abnahmetest

1. Lab-APK neben der stabilen Bob-App installieren und **nur** den Labordienst
   für diesen Test aktivieren. Zuvor laufende Leseaufträge stoppen.
2. DEGIRO selbst anmelden. Auf einer echten Produktdetailseite die
   12-stellige ISIN eines Euro-Produkts ablesen. Keine Bestandsposition nötig.
3. In der Labor-App zu DEGIRO lesen → Einrichtung und weitere Möglichkeiten →
   „Stop-Loss vorbereiten und nach separater Freigabe Order senden“ wechseln.
4. Im deutlich als **LABOR OHNE POSITION** markierten Abschnitt ISIN, 1 Stück
   und einen fiktiven EUR-Stopp eingeben; „LABOR · fiktive Werte in
   DEGIRO-Felder eintragen · keine Order“ antippen.
5. Den Hinweis „Nur Labortest · KEINE gehaltene Position“ bestätigen.
   Bob kann nur die eindeutig erkannte Verkaufsmaske öffnen, Stop Loss wählen,
   die beiden Eingabefelder schreiben und zurücklesen. Der Nutzer darf **nicht**
   selbst „Order platzieren“ oder „Order bestätigen“ drücken.
6. Status ablesen: `LAB_FELDER_GEPRUEFT` bedeutet ausschließlich, dass
   Eingabe und erneute Sichtkontrolle auf dem Gerät gelangen. Falls die Maske
   wegen fehlenden Bestands nicht verfügbar ist, ist ein Abbruch korrekt.
7. Die DEGIRO-Ordermaske ohne Absendung verlassen; kein Echtgeldauftrag
   und kein Kauf zum Zweck dieses Tests. Erst nach realem Samsung-Abnahmetest
   die tatsächliche Broker-UI-Kompatibilität behaupten.

Das vorher erfolgreich geprüfte Offline-Mock muss nicht wiederholt werden.
