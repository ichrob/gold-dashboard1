package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class LoginDialogPolicyTest {
    private val offer = setOf(LoginDialogPolicy.OFFER, LoginDialogPolicy.BODY, "Abbrechen", "Bestätigen")
    private val notice = setOf(LoginDialogPolicy.NOTICE, "Schließen")
    private val fingerprint = setOf("DEGIRO", "Fingerabdruck scannen", "Cancel")
    @Test fun knownDialogsRequireTheCorrectPhaseAndFullMarkers() {
        assertEquals(LoginDialogPolicy.Kind.NOTICE, LoginDialogPolicy.identify(true, false, true, notice, false))
        assertNull(LoginDialogPolicy.identify(true, false, true, notice, true))
        assertEquals(LoginDialogPolicy.Kind.OFFER, LoginDialogPolicy.identify(true, false, true, offer, true))
        assertNull(LoginDialogPolicy.identify(true, false, true, offer, false))
        for (label in offer) assertNull(LoginDialogPolicy.identify(true, false, true, offer - label, true))
        assertNull(LoginDialogPolicy.identify(false, false, true, offer, true))
        assertNull(LoginDialogPolicy.identify(true, false, true, setOf("Abbrechen"), true))
        assertNull(LoginDialogPolicy.identify(true, false, true, offer + "Cancel", true))
    }
    @Test fun portfolioPromotionCannotBeMistakenForMarketsAndOnlyMatchesAfterPin() {
        val promo = setOf(LoginDialogPolicy.PROMO_TITLE + " 📈", LoginDialogPolicy.PROMO_CTA)
        val markets = setOf("Märkte", "News", "Terminkalender", "Indizes", "Mit Namen, ISIN oder Symbol suchen")
        assertTrue(LoginDialogPolicy.verifiedMarkets(markets, true))
        assertFalse(LoginDialogPolicy.verifiedMarkets(markets + promo, true))
        for (marker in promo) {
            assertFalse(LoginDialogPolicy.verifiedMarkets(markets + marker, true))
            assertNull(LoginDialogPolicy.identify(true, false, true, promo - marker, true))
        }
        assertEquals(LoginDialogPolicy.Kind.PORTFOLIO_PROMO,
            LoginDialogPolicy.identify(true, false, true, promo, true))
        assertNull(LoginDialogPolicy.identify(true, false, true, promo, false))
        assertNull(LoginDialogPolicy.identify(false, true, true, promo, true))
        assertNull(LoginDialogPolicy.identify(true, false, false, promo, true))
        for (unsafe in listOf("Order bestätigen", "Bestätigen", "PassCode", "Abbrechen", LoginDialogPolicy.OFFER))
            assertNull(LoginDialogPolicy.identify(true, false, true, promo + unsafe, true))
        assertNull(LoginDialogPolicy.identify(true, false, true, setOf("X"), true))
        assertFalse(LoginDialogPolicy.PROMO_CTA in LoginDialogPolicy.promoCloseLabels)
        assertFalse("Bestätigen" in LoginDialogPolicy.promoCloseLabels)
    }
    @Test fun fingerprintRequiresSystemOwnershipAndDegiroAssociation() {
        assertEquals(LoginDialogPolicy.Kind.FINGERPRINT, LoginDialogPolicy.identify(false, true, true, fingerprint, false))
        assertNull(LoginDialogPolicy.identify(false, false, true, fingerprint, false))
        assertNull(LoginDialogPolicy.identify(false, true, false, fingerprint, false))
        assertNull(LoginDialogPolicy.identify(false, true, true, fingerprint - "DEGIRO", false))
        assertNull(LoginDialogPolicy.identify(false, true, true, fingerprint, true))
        assertNull(LoginDialogPolicy.identify(false, true, true, setOf("DEGIRO", "Cancel"), false))
    }
    @Test fun stableObservationRequiresTimeAndResetsWhenTargetMoves() {
        val b = LoginDialogBudget()
        assertFalse(b.stable("a", 0)); assertFalse(b.stable("a", 1000)); assertTrue(b.stable("a", 2000))
        assertFalse(b.stable("b", 3000)); assertFalse(b.stable("b", 4000)); assertTrue(b.stable("b", 5000))
        b.resetObservation(); assertFalse(b.stable("b", 6000))
    }
    @Test fun acceptedActionNeverGrantsRetryOrDisappearanceProof() {
        val b = LoginDialogBudget()
        assertTrue(b.reserve(LoginDialogPolicy.Kind.FINGERPRINT, 1000))
        assertFalse(b.reserve(LoginDialogPolicy.Kind.NOTICE, 2000))
        assertFalse(b.expired(6999)); assertTrue(b.expired(7000))
        b.gone(); assertFalse(b.expired(8000))
        assertFalse(b.reserve(LoginDialogPolicy.Kind.FINGERPRINT, 8000))
        assertTrue(b.reserve(LoginDialogPolicy.Kind.NOTICE, 8000))
        b.gone(); assertTrue(b.reserve(LoginDialogPolicy.Kind.OFFER, 10000))
        b.gone(); assertFalse(b.reserve(LoginDialogPolicy.Kind.OFFER, 11000))
    }
    @Test fun normalizationOnlyCollapsesWhitespace() {
        assertEquals("TouchID / FaceID aktivieren", LoginDialogPolicy.normalize(" TouchID / FaceID\n aktivieren "))
        assertNotEquals("Abbrechen", LoginDialogPolicy.normalize("Bestätigen"))
    }
    @Test fun diagnosticKeepsAllMissingMarkersWithoutRetainingLabels() {
        val labels = setOf("Cancel", "Fingerabdruck scannen", "synthetic private text")
        val check = LoginDialogCheck.markersRejected(LoginDialogCheck.Owner.SAMSUNG_BIOMETRICS,
            false, true, false, labels)
        assertEquals(LoginDialogCheck.Stage.MARKER_CHECK, check.stage)
        assertEquals(LoginDialogCheck.Phase.BEFORE_PIN, check.phase)
        assertTrue(check.systemVerified); assertFalse(check.degiroContext); assertFalse(check.degiroLabel)
        assertTrue(check.biometricLabel); assertTrue(check.cancelLabel); assertFalse(check.cancelAmbiguous)
        assertFalse(check.toString().contains("synthetic private text"))
        assertFalse(check.toString().contains("Fingerabdruck scannen"))
        assertNull(LoginDialogPolicy.identify(false, true, false, labels, false))
    }
    @Test fun diagnosticDistinguishesOwnerFailureFromUnqueriedMarkersAndAmbiguity() {
        val owner = LoginDialogCheck.ownerRejected(LoginDialogCheck.Owner.OTHER, true)
        assertEquals(LoginDialogCheck.Stage.OWNER_CHECK, owner.stage)
        assertEquals(LoginDialogCheck.Phase.AFTER_PIN, owner.phase)
        assertFalse(owner.systemVerified); assertFalse(owner.degiroContext); assertFalse(owner.degiroLabel)
        assertFalse(owner.biometricLabel); assertFalse(owner.cancelLabel); assertFalse(owner.cancelAmbiguous)
        val ambiguous = LoginDialogCheck.markersRejected(LoginDialogCheck.Owner.SYSTEM_UI,
            false, true, true, fingerprint + "Abbrechen")
        assertTrue(ambiguous.cancelAmbiguous); assertFalse(ambiguous.cancelLabel)
        assertNull(LoginDialogPolicy.identify(false, true, true, fingerprint + "Abbrechen", false))
    }
    @Test fun observedSamsungPromptUsesItsVisibleDegiroLabelWithoutBackgroundWindow() {
        val owner = LoginDialogCheck.Owner.SAMSUNG_BIOMETRICS
        val diagnostic = LoginDialogCheck.markersRejected(owner, false, true, false, fingerprint)
        assertTrue(diagnostic.systemVerified); assertFalse(diagnostic.degiroContext)
        assertTrue(diagnostic.degiroLabel); assertTrue(diagnostic.biometricLabel)
        assertTrue(diagnostic.cancelLabel); assertFalse(diagnostic.cancelAmbiguous)
        assertEquals(LoginDialogPolicy.Kind.FINGERPRINT,
            LoginDialogPolicy.identify(false, true, false, fingerprint, false, owner))
    }
    @Test fun samsungVisibleContextStillRequiresEveryMarkerOwnerAndPreEntryPhase() {
        val samsung = LoginDialogCheck.Owner.SAMSUNG_BIOMETRICS
        for (owner in listOf(null, LoginDialogCheck.Owner.SYSTEM_UI, LoginDialogCheck.Owner.DEGIRO, LoginDialogCheck.Owner.OTHER))
            assertNull(LoginDialogPolicy.identify(false, true, false, fingerprint, false, owner))
        assertNull(LoginDialogPolicy.identify(false, false, false, fingerprint, false, samsung))
        assertNull(LoginDialogPolicy.identify(false, true, false, fingerprint, true, samsung))
        for (label in fingerprint)
            assertNull(LoginDialogPolicy.identify(false, true, false, fingerprint - label, false, samsung))
        assertNull(LoginDialogPolicy.identify(false, true, false, fingerprint + "Abbrechen", false, samsung))
        assertNull(LoginDialogPolicy.identify(false, true, false, (fingerprint - "Cancel") + "Cancel order", false, samsung))
        assertNull(LoginDialogPolicy.identify(false, true, false, (fingerprint - "DEGIRO") + "Other app", false, samsung))
        assertNull(LoginDialogPolicy.identify(false, true, false, (fingerprint - "Cancel") + "Bestätigen", false, samsung))
    }

    @Test fun fingerprintReturnGraceRequiresAcceptedActionAndExpiresWithoutExtension() {
        val b = LoginDialogBudget()
        assertFalse(b.awaitingFingerprintReturn(1000, false))
        b.accepted(LoginDialogPolicy.Kind.FINGERPRINT)
        assertFalse(b.awaitingFingerprintReturn(1000, false))
        assertTrue(b.reserve(LoginDialogPolicy.Kind.FINGERPRINT, 1000))
        assertFalse(b.awaitingFingerprintReturn(1001, false))
        b.accepted(LoginDialogPolicy.Kind.NOTICE)
        assertFalse(b.awaitingFingerprintReturn(1001, false))
        b.accepted(LoginDialogPolicy.Kind.FINGERPRINT)
        assertFalse(b.awaitingFingerprintReturn(999, false))
        for (now in listOf(1000L, 2000L, 3999L)) {
            assertTrue(b.awaitingFingerprintReturn(now, false))
            b.resetObservation()
            b.accepted(LoginDialogPolicy.Kind.FINGERPRINT)
        }
        assertFalse(b.awaitingFingerprintReturn(4000, false))
        assertFalse(b.awaitingFingerprintReturn(5000, false))
        assertTrue(b.expired(7000))
        assertFalse(b.reserve(LoginDialogPolicy.Kind.FINGERPRINT, 8000))
    }
    @Test fun returnGraceCannotApplyAfterPinOrOtherDialogActions() {
        for (kind in LoginDialogPolicy.Kind.values()) {
            val b = LoginDialogBudget()
            assertTrue(b.reserve(kind, 1000)); b.accepted(kind)
            assertFalse(b.awaitingFingerprintReturn(1001, true))
            if (kind != LoginDialogPolicy.Kind.FINGERPRINT)
                assertFalse(b.awaitingFingerprintReturn(1001, false))
            b.gone()
            assertFalse(b.awaitingFingerprintReturn(1002, false))
            assertFalse(b.reserve(kind, 1003))
        }
    }
    @Test fun returnedNoticeNeedsCompleteMarkersAndFreshStableTargetBeforeClosing() {
        val b = LoginDialogBudget()
        assertTrue(b.reserve(LoginDialogPolicy.Kind.FINGERPRINT, 1000))
        b.accepted(LoginDialogPolicy.Kind.FINGERPRINT)
        assertTrue(b.awaitingFingerprintReturn(2000, false))
        // An unknown owner still cannot identify a notice or authorize a close.
        assertNull(LoginDialogPolicy.identify(false, false, false, notice, false, LoginDialogCheck.Owner.OTHER))
        for (label in notice)
            assertNull(LoginDialogPolicy.identify(true, false, true, notice - label, false))
        assertEquals(LoginDialogPolicy.Kind.NOTICE,
            LoginDialogPolicy.identify(true, false, true, notice, false, LoginDialogCheck.Owner.DEGIRO))
        b.gone()
        assertFalse(b.awaitingFingerprintReturn(2500, false))
        assertFalse(b.stable("notice", 2500))
        assertFalse(b.stable("notice", 3500))
        assertTrue(b.stable("notice", 4500))
        assertTrue(b.reserve(LoginDialogPolicy.Kind.NOTICE, 4500))
        b.accepted(LoginDialogPolicy.Kind.NOTICE)
        assertFalse(b.awaitingFingerprintReturn(4501, false))
        b.gone()
        assertFalse(b.reserve(LoginDialogPolicy.Kind.FINGERPRINT, 5000))
        assertFalse(b.reserve(LoginDialogPolicy.Kind.NOTICE, 5000))
    }

    @Test fun ownerDiagnosticClassifiesMetadataWithoutRetainingPackageNames() {
        val own = "ch.bob.test"
        val cases = mapOf<String?, LoginOwnerContext.RootKind>(
            null to LoginOwnerContext.RootKind.EMPTY, "" to LoginOwnerContext.RootKind.EMPTY,
            own to LoginOwnerContext.RootKind.BOB,
            "nl.degiro.trader" to LoginOwnerContext.RootKind.DEGIRO,
            "android" to LoginOwnerContext.RootKind.ANDROID_FRAMEWORK,
            "com.android.systemui" to LoginOwnerContext.RootKind.SYSTEM_UI,
            "com.samsung.android.biometrics.app.setting" to LoginOwnerContext.RootKind.SAMSUNG_BIOMETRICS,
            "com.android.permissioncontroller" to LoginOwnerContext.RootKind.PERMISSION_CONTROLLER,
            "com.google.android.permissioncontroller" to LoginOwnerContext.RootKind.PERMISSION_CONTROLLER,
            "private.other.application" to LoginOwnerContext.RootKind.OTHER)
        for ((pkg, expected) in cases) {
            val kind = LoginOwnerContext.classify(pkg, own)
            assertEquals(expected, kind)
            val context = LoginOwnerContext(kind, LoginOwnerContext.RootKind.UNAVAILABLE, false,
                LoginOwnerContext.FingerprintProgress.NOT_REQUESTED)
            val check = LoginDialogCheck.ownerRejected(LoginDialogCheck.Owner.OTHER, false, context)
            assertEquals(context, check.ownerContext)
            assertFalse(check.toString().contains("private.other.application"))
            assertFalse(check.degiroLabel); assertFalse(check.cancelLabel)
        }
    }
    @Test fun fingerprintDiagnosticDistinguishesNoActionReservationAcceptanceAndReturn() {
        val b = LoginDialogBudget()
        assertEquals(LoginOwnerContext.FingerprintProgress.NOT_REQUESTED, b.fingerprintProgress(1000))
        b.accepted(LoginDialogPolicy.Kind.FINGERPRINT)
        assertEquals(LoginOwnerContext.FingerprintProgress.NOT_REQUESTED, b.fingerprintProgress(1000))
        assertTrue(b.reserve(LoginDialogPolicy.Kind.FINGERPRINT, 1000))
        assertEquals(LoginOwnerContext.FingerprintProgress.REQUESTED, b.fingerprintProgress(1000))
        b.accepted(LoginDialogPolicy.Kind.FINGERPRINT)
        assertEquals(LoginOwnerContext.FingerprintProgress.ACCEPTED_WAIT, b.fingerprintProgress(3999))
        assertEquals(LoginOwnerContext.FingerprintProgress.ACCEPTED_EXPIRED, b.fingerprintProgress(4000))
        b.gone()
        assertEquals(LoginOwnerContext.FingerprintProgress.RETURNED, b.fingerprintProgress(4001))
        assertTrue(b.reserve(LoginDialogPolicy.Kind.NOTICE, 5000)); b.accepted(LoginDialogPolicy.Kind.NOTICE)
        assertEquals(LoginOwnerContext.FingerprintProgress.RETURNED, b.fingerprintProgress(5001))
        assertFalse(b.awaitingFingerprintReturn(5001, false))
        assertFalse(b.reserve(LoginDialogPolicy.Kind.FINGERPRINT, 5001))
    }

    @Test fun rejectedPackageMetadataIsBoundedAndNeverAcceptsInputOrScreenText() {
        for (name in listOf<String?>(null, "", "12345", "Schließen", "Bitte geben Sie Ihren PassCode ein",
            "user@example.test", "com.example app", "com.example\\n", "com..example",
            "com.1example", "com." + "a".repeat(201), "a.".repeat(17) + "a")) {
            assertFalse(LoginPackageEvidence.validName(name))
            assertNull(LoginPackageEvidence.create(name, LoginPackageEvidence.Resolution.NOT_RESOLVED))
        }
        for (resolution in LoginPackageEvidence.Resolution.values()) {
            val evidence = LoginPackageEvidence.create("com.example.dialog", resolution)
            assertNotNull(evidence); assertEquals("com.example.dialog", evidence!!.name)
            assertEquals(resolution, evidence.resolution)
        }
    }

    @Test fun confirmedMarketsMatchesTheActualSamsungViewWithoutBottomBarLabels() {
        // The screenshot shows Markets/News/Calendar, Indices and the full
        // product-search prompt. Android may omit the bottom tab buttons.
        val screen = setOf("Märkte", "News", "Terminkalender", "Indizes",
            "Mit Namen, ISIN oder Symbol suchen")
        assertTrue(LoginDialogPolicy.verifiedMarkets(screen, false))
        assertTrue(LoginDialogPolicy.verifiedMarkets(screen, true))
        assertTrue(LoginDialogPolicy.verifiedMarkets(screen + "Favoriten" + "Portfolio", false))
        for (required in listOf("Märkte", "Indizes", "Mit Namen, ISIN oder Symbol suchen",
                "News", "Terminkalender"))
            assertFalse(LoginDialogPolicy.verifiedMarkets(screen - required, false))
        val nav = setOf("Märkte", "News", "Terminkalender", "Favoriten", "Portfolio")
        assertFalse(LoginDialogPolicy.verifiedMarkets(nav, true))
        assertFalse(LoginDialogPolicy.verifiedMarkets(screen - "Indizes", true))
        for (login in listOf("Haben Sie Ihren Code vergessen?", "Forgot your passcode?",
            "Forgot your code?", "PassCode", LoginDialogPolicy.NOTICE, LoginDialogPolicy.OFFER,
            "Schließen", "Abbrechen", "Order bestätigen")) {
            assertTrue(LoginDialogPolicy.verifiedMarkets(screen + login, false))
            assertTrue(LoginDialogPolicy.verifiedMarkets(screen + login, true))
        }
    }
    @Test fun recognisesAuthenticatedRecentSearchLanding() {
        val screen = setOf("Mit Namen, ISIN oder Symbol suchen", "Märkte", "Favoriten",
            "Portfolio", "Nach Produkttyp durchsuchen", "Alle löschen")
        assertTrue(LoginDialogPolicy.verifiedMarkets(screen, false))
        for (label in screen) assertFalse(LoginDialogPolicy.verifiedMarkets(screen - label, false))
        assertTrue(LoginDialogPolicy.verifiedMarkets(screen + "Order bestätigen", true))
        assertFalse(LoginDialogPolicy.verifiedMarkets(screen + "Order bestätigen" + "Abbrechen", true))
    }
}
