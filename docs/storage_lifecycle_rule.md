# Verbindliche Bob-Speicherregel (bob-storage-lifecycle-v1)

Beschluss vom 28.11.2026: Überflüssige Daten zeitnah löschen. Große Daten zusammenfassen, komprimieren und speichern. Keine unnötigen Mehrfachsicherungen.

## Dauerhafter Ablauf
1. **Vor dem Speichern:** Identische Inhalte nicht erneut speichern, sofern Schlüssel, Zeitbezug und Herkunft erhalten bleiben. Ein neuer Sammelbericht darf einen älteren erst ersetzen, wenn dessen vollständiger Inhalt nachweislich im erhaltenen Bestand steckt.
2. **Redundante Berichte:** Nachweislich ersetzte Berichtsmarker nach 24 Stunden in begrenzten Transaktionen bereinigen; die zwei neuesten Stände bleiben erhalten. Keine zusätzliche Vollsicherung der bereits redundant belegten Kopie. Unbekannte oder nicht vollständig abgedeckte Inhalte bleiben erhalten.
3. **Große abgeschlossene Daten:** Bestehende Fachzusammenfassungen weiterführen. Benötigte Originaldetails verlustfrei in kleinen gzip-Blöcken komprimieren, nur bei tatsächlich kleinerem Ergebnis. Bestehenden privaten Archivspeicher nutzen; kein neuer kostenpflichtiger Tarif. Original-Payloads erst nach erfolgreich geprüftem Abruf und exaktem Inhaltsvergleich durch kleine Referenzen ersetzen. Schlüssel, Zeitstempel, Quellen und fachlich notwendige Nachweise behalten.
4. **Betrieb:** Laufende Trades, Simulationen und Analysen nicht durch Löschung oder Ressourcenentzug beeinträchtigen. Bestehende Freigaben, Lastgrenzen und Wiederanlaufregeln bleiben bestehen. Bei Fehlern Original erhalten und Grund protokollieren.
5. **Messung:** Quellbytes, komprimierte Bytes, Referenzbytes und tatsächlich freigewordenen Datenbank-/Datenträgerplatz getrennt ausweisen. Kein Erfolg allein aufgrund theoretischer Kompressionsquoten. PostgreSQL kann freigewordene Seiten zunächst intern wiederverwenden; keine unkoordinierte Volltabellen-Reorganisation.

## Anwendung auf den Bestand
Priorität: bob_decision_audit, bob_diagnostic_history, bob_metric_checks (zusammen rund 750,7 MB gemessene Relationengröße einschließlich Index-/TOAST-Anteilen). Das ist keine nachgewiesene Menge löschbarer Daten. Bestehende Aufgaben #1329, #1726 und #2224 koordinieren die Bestandssanierung; keine zweite parallele Migration.

## Technische Verankerung
storage_lifecycle_policy.py ist die gemeinsame Regelquelle. Die vorhandenen Cold-Metrics- und Cold-Analysis-Pfade nutzen die begrenzte, lokal geprüfte Komprimierung. Die bestehende kumulative Berichtsbereinigung nutzt die zentrale 24-Stunden-Frist. Eine verlustfreie lokale Kompression allein ist keine Freigabe zum Entfernen von Originalen. Freigabe und Live-Nachweis der Bestandsmigration bleiben eigenständige Schritte.
