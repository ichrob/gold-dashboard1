package ch.bob.degirocompanion

/** Discoverability only: listing a tool never grants permission or proves device acceptance. */
internal object WorkflowToolCatalog {
    data class Tool(val number: Int, val name: String, val status: String, val detail: String)
    val tools = listOf(
        Tool(1,"Bildschirmverständnis","Vorhandene Grundlage","Bedienbaum und stabile Ansichten lesen. Unvollständige oder geschützte Ansichten werden nicht als Erfolg gewertet."),
        Tool(2,"Symbolerkennung","Vorhandene Grundlage","Unter Lernen können Symbole erklärt und lokal wiedererkannt werden. Mehrdeutige Treffer bleiben ohne Aktion."),
        Tool(3,"Klickflächenanalyse","Ausbau in Prüfung","Beschriftungen ihren bedienbaren Elementen zuordnen. Favoriten-Reparatur wird getrennt am Gerät abgenommen."),
        Tool(4,"Fensterüberwachung","Vorhandene Grundlage","Aktive App, Fenster und Gerätezustand prüfen. Andere Apps erhalten keine Aktion des laufenden Auftrags."),
        Tool(5,"Bildschirmvergleich","Vorhandene Grundlage","Erwartetes Ergebnis nach dem Schritt beobachten; ein angenommener Klick allein genügt nicht."),
        Tool(6,"Methodenwechsel","Begrenzter Ausbau","Favoriten: semantischer Klick, lokal erkannte Schrift und unterschiedliche Positionen innerhalb derselben unabhängig bestätigten Zielfläche. Jede Methode getrennt protokolliert; Geräteerfolg noch offen."),
        Tool(7,"Navigationsgedächtnis","Vorhandene Grundlage","Erfolgreiche lokal bestätigte Abläufe in der bestehenden Bibliothek speichern."),
        Tool(8,"Fehlergedächtnis","Ausbau in Prüfung","Fehlerverlauf und exakte Zuordnung eines fehlgeschlagenen Wegs. Kein ungeprüftes Überschreiben anderer Wege."),
        Tool(9,"Zielplanung","Vorhandene Grundlage","Aufträge aus erlaubten, eindeutigen Schritten zusammenstellen. Vorschläge sind keine Ausführungsfreigabe."),
        Tool(10,"Fähigkeiten kombinieren","Vorhandene Grundlage","Geprüfte Navigation und Routinen verbinden. Mehrdeutige Wege bleiben ohne automatische Aktion."),
        Tool(11,"Selbsttest","Ausbau in Prüfung","Isolierte lokale Testumgebung und Android-Labor; eine Geräteprüfung bleibt separat erforderlich."),
        Tool(12,"Lernbewertung","Lokale Zählung","Nur vollständig bestätigte Aufträge als Erfolg zählen. Aktuelle Version getrennt betrachten, Abbrüche separat."),
        Tool(13,"Wiederherstellung","Begrenzter Ausbau","Auftrag nur nach neuem Zustandsnachweis fortsetzen. STOPP, Frist und App-Wechsel beachten."),
        Tool(14,"Ressourcenüberwachung","Lokale Momentaufnahme","RAM, freier Gerätespeicher, Akku und Auftragsgrenzen auf Anfrage anzeigen; keine zusätzliche Dauerüberwachung."),
        Tool(15,"KI-Fehleranalyse","Vorhandene Grundlage","Fehlerzentrale und konkrete Diagnosecodes nutzen. Nicht als selbstständig abgeschlossene Reparatur ausgeben.")
    )
}
