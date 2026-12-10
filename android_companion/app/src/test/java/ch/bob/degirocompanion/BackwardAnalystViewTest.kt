package ch.bob.degirocompanion

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import java.time.Instant

class BackwardAnalystViewTest {
    private val now = Instant.parse("2026-12-10T16:01:00Z")
    private fun report() = JSONObject("""{
      "schema":"backward-analyst-handset-v1","status":"evaluated",
      "observedAt":"2026-12-10T16:00:45Z","end":"2026-12-10T15:58:00Z",
      "stale":false,"modelOnly":true,"realOrders":false,"booking":false,
      "listed":9,"eligible":7,"causalCount":0,
      "windows":[{"label":"60m","status":"evaluated","expected":60,"available":60,"underlyingMovePct":-0.8597}],
      "products":[{"isin":"DE000FB1U256","direction":"LONG","bestScenarioNetEur":95.39,
        "worstScenarioNetEur":-187.25,"causalCount":0,"causalLosses":0}]
    }""")
    @Test fun reportIncludesBothOutcomesAndModelDisclosure() {
        val s = BackwardAnalystView.formatReport(report(),now)
        assertTrue(s.contains("7/9"))
        assertTrue(s.contains("60/60 Kerzen"))
        assertTrue(s.contains("17:00 Uhr"))
        assertTrue(s.contains("+95,39"))
        assertTrue(s.contains("-187,25"))
        assertTrue(s.contains("Keine echten historischen Geld-/Briefkurse"))
        assertTrue(s.contains("Keine Orders oder Buchungen"))
    }
    @Test fun staleAndMissingValuesAreExplicit() {
        val r = report().put("stale", true).put("eligible",JSONObject.NULL)
        val s = BackwardAnalystView.formatReport(r,now)
        assertTrue(s.contains("älterer Bericht"))
        assertTrue(s.contains("–/9"))
    }
    @Test(expected=IllegalArgumentException::class) fun unsafeReportRejected() {
        BackwardAnalystView.formatReport(report().put("realOrders",true),now)
    }
    @Test(expected=IllegalArgumentException::class) fun futureReportRejected() {
        BackwardAnalystView.formatReport(report().put("observedAt","2026-12-11T16:00:00Z"),now)
    }
}
