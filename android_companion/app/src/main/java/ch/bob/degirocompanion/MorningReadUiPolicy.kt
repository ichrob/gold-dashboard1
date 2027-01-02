package ch.bob.degirocompanion

/** One primary action and finite, opt-out automatic diagnostic handoff. */
internal object MorningReadUiPolicy {
    enum class Action { OPEN, SEND, SETUP, START }
    /** A consented read may be stopped only by an explicit confirmed owner
     * action. An idle tap must not delete previously captured diagnostics. */
    fun stopConfirmationRequired(remote:Boolean,gold:Boolean,detail:Boolean,
                                 read:Boolean,pin:Boolean,handoff:Boolean,
                                 upload:Boolean):Boolean =
        remote || gold || detail || read || pin || handoff || upload
    fun action(running:Boolean,pending:Boolean,enabled:Boolean,connected:Boolean):Action = when {
        running -> Action.OPEN
        pending -> Action.SEND
        !enabled || !connected -> Action.SETUP
        else -> Action.START
    }
    fun automatic(enabled:Boolean,autoReturn:Boolean,running:Boolean,interactive:Boolean,locked:Boolean,
                  version:String,lastAttempt:String):Boolean = enabled && autoReturn && !running && interactive && !locked &&
        version.isNotEmpty() && version!=lastAttempt
    fun reason(code:String):String=when(code) {
        "START_BUSY" -> "Anderer DEGIRO-Lese- oder Anmeldevorgang läuft."
        "START_SERVICE_NOT_READY" -> "Android-Lesedienst/Leseprüfung nicht vollständig eingeschaltet. Unter Einrichtung prüfen."
        "START_DIAGNOSTICS_UNPAIRED" -> "Automatische Diagnose noch nicht verbunden oder freigegeben."
        "START_DEGIRO_MISSING" -> "DEGIRO-App auf Samsung nicht erreichbar."
        "START_PIN_TEST_MISSING" -> "Lokale DEGIRO-PIN eingerichtet, aber der sichere Ein-Ziffer-Tastaturtest fehlt."
        "START_PIN_UNAVAILABLE" -> "Lokale PIN nicht verfügbar; Samsung muss entsperrt sein."
        "START_SESSION_FAILED" -> "Bob konnte keine gültige Lesesitzung starten."
        "START_LAUNCH_FAILED" -> "Android hat das Öffnen der DEGIRO-App abgelehnt."
        "START_OTHER" -> "Start abgebrochen; lokale Statuszeile unter Bob starten beachten."
        "LIST_RESTORE_NO_TARGET" -> "Suchleiste noch nicht erreichbar; Android meldet kein eindeutiges Scrollziel"
        "LIST_RESTORE_LIMIT" -> "Suchleiste nach vier Scrollversuchen noch nicht erkannt"
        "LIST_RESTORE_REJECTED" -> "Android hat das Zurückscrollen zur Suche abgelehnt"
        "RESULT_TAP_SENT" -> "Passenden Produktnamen angetippt; Detailansicht wird geprüft"
        "RESULT_TAP_REJECTED" -> "Produktname erkannt, aber sicherer Fingertipp nicht möglich"
        "LIST_GENERIC_TURBO_UNFILTERED" -> "DEGIRO zeigt den ungefilterten Turbo-Gesamtkatalog statt der Gold-Suche; kein Goldprodukt importiert."
        "LIST_GENERIC_TURBO_START_BACK_SENT" -> "DEGIRO war schon im allgemeinen Turbo-Katalog; einmaliges sicheres Zurück zur Gold-Suche gesendet."
        "LIST_GENERIC_TURBO_RETURN_SENT" -> "Falschen Turbo-Gesamtkatalog erkannt; einmaliges sicheres Zurück zur Gold-Suche gesendet."
        "LIST_GENERIC_TURBO_RETURN_FAILED" -> "Rückkehr aus dem falschen Turbo-Gesamtkatalog konnte nicht sicher ausgelöst werden."
        "LIST_GENERIC_TURBO_RETURN_STUCK" -> "DEGIRO blieb nach dem erlaubten Zurück auf dem ungefilterten Turbo-Gesamtkatalog. Kein weiterer Klick."
        "LIST_GOLD_SEARCH_NOT_RESTORED" -> "Gold-Suche nach Rückkehr aus der Turbo-Liste nicht eindeutig wiederhergestellt."
        "LIST_GOLD_PREVIEW_DIRECT" -> "Gold und Hebelprodukte erkannt: vorhandene Top-Ergebnisse direkt lesen; kein Wechsel zum allgemeinen Turbo-Katalog."
        "LIST_GOLD_PREVIEW_CAPTURE_FALLBACK" -> "Wieder bei Gold-Top-Ergebnissen: sichere Listenaufnahme statt des falsch führenden Gesamtkatalog-Links."
        "LIST_ALL_RESULTS_LINK_UNSAFE" -> "Gold-Gesamtergebnis-Link nicht als isoliertes sicheres Tippziel bestätigt."
        "LIST_ALL_RESULTS_TAP_SENT" -> "Gold-Gesamtergebnis-Link angetippt; tatsächliche Zielseite wird vor jeder Übernahme geprüft"
        "LIST_ALL_RESULTS_TAP_REJECTED" -> "Alle Ergebnisse erkannt, aber DEGIRO hat den sicheren Link-Tipp abgelehnt"
        "LIST_ALL_RESULTS_NO_PROGRESS" -> "Alle Ergebnisse angetippt, aber keine bestätigte neue Trefferliste sichtbar; Versuch sicher beendet"
        "LIST_TOP_RESULTS_MISSING" -> "Top-Ergebnisliste nicht erkannt; Gesamtkatalog wird nicht geöffnet"
        "LIST_TOP_RESULTS_OVERFLOW", "LIST_TOP_RESULTS_INCOMPLETE" -> "Zehn Top Ergebnisse noch nicht vollständig erfasst; keine neue Morgenliste übernommen"
        "LOCAL_RESEARCH_ACTIVE" -> "Nur lokale ISIN-Recherche aus noch nicht bestätigter Goldliste. Keine Weitergabe oder Handelsfreigabe."
        "LOCAL_RESEARCH_START_BLOCKED" -> "Die sichere Gold-Suche vor der lokalen ISIN-Recherche konnte nicht bestätigt werden. Keine Eingabe ausgeführt."
        "LIST_IMAGES_DELIVERED" -> "Listenbilder gespeichert; Bob prüft die Übernahme auf dem Server"
        "LIST_FIRST_CAPTURED" -> "Erstes Listenbild gespeichert; weiter scrollen"
        "LIST_UPLOAD_FAILED" -> "Listenbilder lokal gespeichert; Übertragung nicht bestätigt"
        "LIST_SCROLL_UNAVAILABLE", "LIST_SCROLL_REJECTED", "LIST_SCROLL_NO_PROGRESS" -> "Liste konnte nicht nachweisbar gescrollt werden; keine neue Morgenliste übernommen"
        "LIST_CAPTURE_FAILED" -> "Android hat die Listenaufnahme nicht geliefert; Screenshot-Berechtigung oder geschützte Ansicht prüfen"
        "LIST_CAPTURE_ANDROID_VERSION" -> "Automatische Fensteraufnahme benötigt Android 14 oder neuer"
        "KEYBOARD_HIDE_FAILED" -> "Tastatur konnte nicht geschlossen werden"
        "STOPPED" -> "Prüfung angehalten; genauer Auslöser nicht protokolliert"
        "SEARCH_NO_PROGRESS" -> "Suchfläche reagiert nicht; begrenzte Suchversuche ausgeschöpft"
        "SEARCH_TRANSITION_PENDING" -> "Warte auf das Suchfeld"
        "SEARCH_RETRY_PARENT" -> "Übergeordnete Suchfläche prüfen"
        "CONNECTION_ERROR" -> "DEGIRO zeigt einen Verbindungsfehler. Lauf angehalten; nach wiederhergestellter Verbindung erneut starten."
        "SEARCH_MISSING" -> "DEGIRO-Suche nicht erkannt"
        "LIST_CAPTURE_WINDOW_CHANGED" -> "DEGIRO-Fenster gewechselt. Beim Einlesen DEGIRO im Vordergrund lassen."
        "SEARCH_TREE_EMPTY" -> "Android liefert keine lesbare Suchbeschriftung"
        "SEARCH_NOT_ACTIONABLE" -> "Suchbeschriftung erkannt, aber keine bedienbare Suchfläche"
        "GOLD_IDENTITIES_MISSING" -> "Goldsuche geöffnet; noch keine eindeutigen Goldhebel-Treffer mit sichtbarer ISIN"
        "SEARCH_AMBIGUOUS" -> "Suchfläche nicht eindeutig"
        "RESULT_MISSING" -> "Kein eindeutiger ISIN-Treffer"
        "READ_TIMEOUT" -> "Zeitlimit beim Lesen erreicht"
        "LOGIN_HANDOFF_NO_ROOT" -> "DEGIRO-Anmeldung bestätigt, aber Android liefert die Marktansicht nach kurzer Prüfung nicht. Bob starten erneut drücken."
        "LOGIN_HANDOFF_OTHER_APP" -> "Nach der Anmeldung ist DEGIRO nicht mehr im Vordergrund. Ohne sicheren DEGIRO-Bildschirm keine Goldsuche."
        "LOGIN_HANDOFF_START_FAILED" -> "DEGIRO erkannt, aber der Lesestart ist fehlgeschlagen. Diagnose prüfen und erneut starten."
        "LOGIN_HANDOFF_DISABLED" -> "DEGIRO erkannt, aber Android-Leseberechtigung wurde deaktiviert."
        "SCREEN_LOCKED" -> "Bildschirm wurde gesperrt"
        "USER_INTERRUPTED" -> "Lesung durch andere Bedienung unterbrochen"
        "USER_STOP" -> "Lesung durch ausdrücklich bestätigte Stopptaste beendet"
        "PROTECTED_VERIFICATION" -> "Sicherheitsabfrage erkannt; bitte selbst in DEGIRO prüfen und anschließend neu starten"
        "PROTECTED_PASSWORD" -> "Passwortfeld sichtbar; zuerst selbst in DEGIRO anmelden"
        "PROTECTED_LOGIN" -> "Anmeldemerkmal sichtbar; Lesen sicher angehalten"
        "PROTECTED_ORDER" -> "Ordermerkmal erkannt; Lesen sicher angehalten"
        "PROTECTED_ORDER_CONFIRM" -> "Merkmal für Orderbestätigung erkannt; Lesen angehalten"
        "PROTECTED_ORDER_TYPE" -> "Merkmal für Ordertyp erkannt; Lesen angehalten"
        "PROTECTED_ORDER_PRICE" -> "Merkmal für Limitpreis erkannt; Lesen angehalten"
        "PROTECTED_ORDER_QUANTITY" -> "Merkmal für Stückzahl erkannt; Lesen angehalten"
        "PROTECTED_SENSITIVE_INPUT" -> "Eingabefeld vom Lesedienst als sensibel eingestuft"
        "PROTECTED_SENSITIVE_CONTENT" -> "Android kennzeichnet einen Ansichtsbereich als sensibel"
        "UNRECOGNIZED_INPUT" -> "Eingabefeld nicht sicher als Produktsuche erkannt"
        "PROTECTED_VIEW" -> "Älterer Sammelstatus; genauer Auslöser nicht erfasst. Keine bestätigte offene Anmeldung."
        "UNSAFE_VIEW" -> "Ansicht nicht sicher als Produktdetail erkannt; Lesen angehalten"
        "IDENTITY_CHANGED" -> "Produktkennung hat gewechselt"
        "QUOTES_UNAVAILABLE" -> "DEGIRO zeigt keine Geld-/Briefkurse; übrige Werte bleiben gespeichert"
        "INVALID_QUOTES" -> "Widersprüchliche Geld- und Briefkurse erkannt. Diese Kurse bleiben gesperrt."
        "RETURN_NOT_CONFIRMED" -> "Zurück zur DEGIRO-Suche nicht bestätigt; Daten gespeichert. Ein frischer Lauf kann erneut gestartet werden."
        "PARTIAL" -> "Produkt teilweise gelesen"
        "COMPLETE" -> "Produkt vollständig gelesen"
        "RUN_TIMEOUT" -> "Zeitlimit des Listenlaufs erreicht"
        "SERVICE_INTERRUPTED" -> "Android-Lesedienst unterbrochen"
        "NAVIGATION_REJECTED" -> "DEGIRO hat den Suchschritt nicht ausgeführt"
        else -> "Leseschritt nicht abgeschlossen ($code)"
    }
}
