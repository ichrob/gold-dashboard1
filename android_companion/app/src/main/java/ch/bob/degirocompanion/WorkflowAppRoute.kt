package ch.bob.degirocompanion

/** Known Gold goals retain the existing reader; other goals use the checked workflow engine. */
internal object WorkflowAppRoute {
    const val DEGIRO = "nl.degiro.trader"
    data class Capability(val title: String, val command: String, val aliases: Set<String> = emptySet())
    // One catalog drives both discoverability and routing to existing local handlers.
    val capabilities = listOf(
        Capability("Gespeicherte PIN einmal eingeben", "DEGIRO entsperren"),
        Capability("Silber-Hebelprodukte suchen", "Suche nach Silber Hebelprodukte"),
        Capability("Gold-Hebelprodukte suchen", "Suche nach Gold Hebelprodukte"),
        Capability("Bob starten", "DEGIRO anmelden und Goldprodukte einlesen", setOf("starte den vollständigen degiro-ablauf", "degiro komplett starten", "jetzt einlesen", "morgenliste jetzt einlesen", "degiro jetzt einlesen")),
        Capability("Gold-Produkte suchen und auslesen", "Gold suchen"),
        Capability("Seite prüfen · DEGIRO öffnen, automatisch scrollen und lesen", "Aktuelles DEGIRO-Produkt einlesen", setOf("produktseite lesen", "degiro produkt lesen")),
        Capability("Zehn Goldprodukte prüfen", "Prüfe meine zehn Goldprodukte",
            setOf("prüfe meine 10 goldprodukte", "prüfe zehn goldprodukte", "prüfe meine zehn gold-produkte")),
        Capability("Morgenliste automatisch von Bob holen und lesen", "Morgenliste holen und lesen"),
        Capability("Unterbrochenen Listenlauf fortsetzen", "Listenlauf fortsetzen"),
        Capability("Gespeicherten Listenlauf an Bob übertragen / erneut versuchen", "Gespeicherte Produktergebnisse übertragen"),
        Capability("Bisherige Morgenliste prüfen / übertragen", "Morgenliste prüfen"),
        Capability("Gelesene Werte in Bob prüfen", "Gelesene Produktwerte anzeigen"),
        Capability("DEGIRO-PIN nur auf diesem Handy einrichten", "DEGIRO-PIN einrichten"),
        Capability("Gespeicherte DEGIRO-PIN löschen", "Gespeicherte DEGIRO-PIN löschen"),
        Capability("PIN-Anmeldeseite technisch prüfen · ohne PIN", "DEGIRO-PIN-Seite prüfen"),
        Capability("Eine Testziffer eingeben und löschen", "DEGIRO-Tastaturtest starten"),
        Capability("Leseprüfung einschalten / Android-Einstellungen", "DEGIRO-Lesedienst einrichten"),
        Capability("Automatische Diagnose verbinden / Freigabe öffnen", "DEGIRO-Diagnose verbinden"),
        Capability("Automatische Diagnose ausschalten", "DEGIRO-Diagnose ausschalten"),
        Capability("ChatGPT-Handy-Sitzung starten · 15 Minuten", "DEGIRO-Handy-Sitzung starten"),
        Capability("Technische Diagnose kopieren", "DEGIRO-Diagnose kopieren"),
        Capability("Einrichtung und weitere Möglichkeiten", "DEGIRO-Einstellungen öffnen"),
        Capability("Prüfung stoppen", "DEGIRO-Prüfung stoppen")
    )
    fun capability(goal: String): Capability? {
        if (localLogin(goal)) return capabilities.single { it.title == "Gespeicherte PIN einmal eingeben" }
        leveragedQuery(goal)?.let { query -> return capabilities.single { it.title == "$query-Hebelprodukte suchen" } }
        if (goldRead(goal)) return capabilities.single { it.title == "Gold-Produkte suchen und auslesen" }
        val text = LocalWorkflow.normalize(WorkflowLanguage.goal(goal)).removeSuffix(".")
        return capabilities.singleOrNull { text == LocalWorkflow.normalize(it.command) ||
            text == LocalWorkflow.normalize(it.title) || text in it.aliases }
    }
    fun asksCapabilities(goal: String) = LocalWorkflow.normalize(WorkflowLanguage.goal(goal)).removeSuffix("?") in setOf(
        "was kannst du", "was kannst du in degiro", "was kannst du bei degiro", "degiro-funktionen", "hilfe")
    fun leveragedQuery(goal: String): String? {
        val text = LocalWorkflow.normalize(WorkflowLanguage.goal(goal)).removeSuffix(".")
        if (text in setOf("silber", "suche silber", "suche nach silber", "silber suchen")) return "Silber"
        val match = Regex("(?:suche (?:nach )?)?(gold|silber)(?:[- ]hebelprodukte| hebelprodukte suchen)").matchEntire(text)
            ?: Regex("suche (?:die )?hebelprodukte (?:für|auf) (gold|silber)").matchEntire(text)
            ?: return null
        return if (match.groupValues[1] == "silber") "Silber" else "Gold"
    }
    fun selectable(app: String) = app == DEGIRO || LocalWorkflow.allowedApp(app)
    // Recognize only a request to use the already enrolled local PIN. No secret
    // values, additional actions, OCR text or cloud proposals enter this route.
    fun localLogin(goal: String): Boolean {
        val text = LocalWorkflow.normalize(WorkflowLanguage.goal(goal)).removeSuffix(".")
        if (text in setOf("degiro entsperren", "degiro anmelden", "bei degiro anmelden",
                "melde mich bei degiro an", "degiro mit gespeicherter pin öffnen",
                "gespeicherte degiro-pin eingeben", "melde dich an", "melde mich an", "melde dich bei degiro an", "bei degiro einloggen")) return true
        return Regex("(?:öffne|starte) (?:die )?degiro(?:-app| app)? und (?:gib|gebe) (?:selbstständig |automatisch )?(?:das passwort|die (?:gespeicherte |lokale )?pin) ein(?: zum öffnen der app)?").matches(text)
    }
    fun goldRead(goal: String): Boolean = LocalWorkflow.normalize(WorkflowLanguage.goal(goal)) in setOf(
        "gold", "gold suchen", "suche gold", "goldprodukte lesen", "gold-produkte suchen und auslesen",
        "schreibe gold in das suchfeld", "schreibe gold in die suche",
        "schreibe \"gold\" in das suchfeld", "schreibe \"gold\" in \"suchfeld\"")
}
