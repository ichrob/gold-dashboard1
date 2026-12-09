package ch.bob.degirocompanion

import android.content.Context

/** Central owner-facing inventory of the settings already enforced by workflows.
 * This is an adapter, not a second store or an execution permission. */
internal object OwnerRuleCatalog {
    enum class Kind { SWITCH, LIMIT, PROTECTION, TECHNICAL }
    data class Rule(
        val id: String, val title: String, val kind: Kind,
        val current: String, val defaultValue: String?,
        val source: String, val group: String? = null,
        val min: Int? = null, val max: Int? = null, val unit: String? = null
    )
    data class Snapshot(
        val limits: WorkflowOwnerLimits,
        val security: WorkflowSecurityPreferences
    )

    fun load(context: Context) = Snapshot(
        WorkflowOwnerSettings.load(context), WorkflowSecuritySettings.load(context)
    )
    fun defaults() = Snapshot(WorkflowOwnerLimits(), WorkflowSecurityPreferences())

    fun rules(snapshot: Snapshot): List<Rule> {
        val l = snapshot.limits
        val s = snapshot.security
        val d = defaults()
        fun limit(id: String, title: String, current: Int, default: Int, min: Int, max: Int, unit: String) =
            Rule(id, title, Kind.LIMIT, current.toString(), default.toString(),
                "WorkflowOwnerSettings", min = min, max = max, unit = unit)
        fun toggle(id: String, title: String, current: Boolean, default: Boolean, group: String) =
            Rule(id, title, Kind.SWITCH, current.toString(), default.toString(),
                "WorkflowSecuritySettings", group)
        return listOf(
            limit("workflow.steps", "Maximale Arbeitsschritte", l.maxSteps, d.limits.maxSteps, 1, WorkflowOwnerLimits.MAX_STEPS, "Schritte"),
            limit("workflow.session", "Maximale Laufzeit", l.sessionMinutes, d.limits.sessionMinutes, 1, WorkflowOwnerLimits.MAX_SESSION_MINUTES, "Minuten"),
            limit("workflow.timeout", "Zeitlimit je Schritt", l.stepTimeoutSeconds, d.limits.stepTimeoutSeconds, 10, WorkflowOwnerLimits.MAX_STEP_TIMEOUT_SECONDS, "Sekunden"),
            limit("workflow.saved", "Maximal gespeicherte Abläufe", l.maxSavedWorkflows, d.limits.maxSavedWorkflows, 1, WorkflowOwnerLimits.MAX_SAVED_WORKFLOWS, "Abläufe"),
            toggle("workflow.readOnly", "Nur lesen, keine automatischen Eingaben", s.readOnlyWorkflows, d.security.readOnlyWorkflows, "ui_restrictions"),
            toggle("workflow.offline", "Externe KI-Hilfe abschalten", s.offlineAiOnly, d.security.offlineAiOnly, "privacy")
        ) + WorkflowProtectionSummary.retained.map { (id, title) ->
            Rule("protection.$id", title, Kind.PROTECTION, "verbindlich", null, "WorkflowProtectionSummary")
        } + WorkflowProtectionSummary.otherConditions.map { (id, title) ->
            Rule("condition.$id", title, Kind.TECHNICAL, "siehe Voraussetzung", null, "WorkflowProtectionSummary")
        }
    }

    /** Unknown or informational IDs cannot become executable switches. */
    fun withSwitch(snapshot: Snapshot, id: String, enabled: Boolean): Snapshot? =
        when (id) {
            "workflow.readOnly" -> snapshot.copy(security = snapshot.security.copy(readOnlyWorkflows = enabled))
            "workflow.offline" -> snapshot.copy(security = snapshot.security.copy(offlineAiOnly = enabled))
            else -> null
        }

    fun withLimit(snapshot: Snapshot, id: String, value: Int): Snapshot? {
        val rule = rules(snapshot).firstOrNull { it.id == id && it.kind == Kind.LIMIT } ?: return null
        if (value < (rule.min ?: return null) || value > (rule.max ?: return null)) return null
        val l = snapshot.limits
        return snapshot.copy(limits = when (id) {
            "workflow.steps" -> l.copy(maxSteps = value)
            "workflow.session" -> l.copy(sessionMinutes = value)
            "workflow.timeout" -> l.copy(stepTimeoutSeconds = value)
            "workflow.saved" -> l.copy(maxSavedWorkflows = value)
            else -> return null
        })
    }

    /** Scope deliberately excludes privacy consent and technical prerequisites. */
    fun withoutUiRestrictions(snapshot: Snapshot): Snapshot =
        snapshot.copy(security = snapshot.security.copy(readOnlyWorkflows = false))

    /** Owner-selected maximum existing convenience limits, not an unlimited run.
     * No change to cloud consent, protected views or transaction permissions. */
    fun expandedLimits(snapshot: Snapshot): Snapshot = snapshot.copy(
        limits = WorkflowOwnerLimits(
            WorkflowOwnerLimits.MAX_STEPS,
            WorkflowOwnerLimits.MAX_SESSION_MINUTES,
            WorkflowOwnerLimits.MAX_STEP_TIMEOUT_SECONDS,
            WorkflowOwnerLimits.MAX_SAVED_WORKFLOWS
        )
    )

    fun researchRule(status: String?) = Rule(
        "research.schedule", "Forschungsplaner auf diesem Gerät", Kind.TECHNICAL,
        status ?: "Status nicht verfügbar", null, "NativeResearchSchedule"
    )

    fun report(rules: List<Rule>): String = rules.joinToString("\n") {
        "${it.id} · ${it.title}: ${it.current}" +
            (it.unit?.let { unit -> " $unit" } ?: "") +
            (it.defaultValue?.let { default -> " (Standard: $default)" } ?: "") +
            " · ${it.source}"
    }

    // Commit via the existing independent stores. The caller must stop active
    // workflows before changing settings and verify both writes independently.
    fun saveLimits(context: Context, snapshot: Snapshot): Boolean =
        WorkflowOwnerSettings.save(context, snapshot.limits)

    fun saveSecurity(context: Context, snapshot: Snapshot): Boolean =
        WorkflowSecuritySettings.save(context, snapshot.security)
}
