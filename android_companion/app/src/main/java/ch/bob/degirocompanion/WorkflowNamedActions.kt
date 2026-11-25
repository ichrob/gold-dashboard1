package ch.bob.degirocompanion

/** Owner commands only; screen text and model output never enter this route. */
internal object WorkflowNamedActions {
    data class Request(val save: Boolean, val name: String)
    private val portfolio = Regex("(?iu)^(?:(?:zeige?|öffne|prüfe|überwache) (?:mir )?)?(?:(?:mein(?:e|en)?|das|die) )?(?:depot(?: und orders)?|portfolio(?: und orders)?|orderübersicht|orders)[.!?]?$")
    fun portfolioRequest(raw: String) = portfolio.matches(raw.trim())

    fun matchesGoal(savedName: String, savedGoal: String, requested: String): Boolean {
        fun normalized(value: String) = LocalWorkflow.normalize(WorkflowLanguage.goal(value))
        val goal = normalized(requested)
        return goal.isNotBlank() && (goal == normalized(savedName) || goal == normalized(savedGoal))
    }

    fun planGoals(raw: String): List<String>? {
        val prefix = Regex("(?iu)^(?:plane|erstelle einen arbeitsplan für)\\s+")
        val match = prefix.find(raw.trim()) ?: return null
        val parts = raw.trim().substring(match.range.last + 1).trimEnd('.', '!')
            .split(Regex("(?iu)\\s*,?\\s*\\b(?:und dann|danach|dann|anschließend)\\b\\s*"))
            .map { it.trim().trimEnd(',').trim() }
        return if (parts.all(::validName)) parts else emptyList()
    }

    fun request(raw: String): Request? {
        val text = raw.trim()
        val save = Regex("(?iu)^speichere (?:den )?letzten (?:auftrag|ablauf) als(?:\\s|$)").find(text)
        val start = Regex("(?iu)^starte (?:den )?ablauf(?:\\s|$)").find(text)
        val prefix = save ?: start ?: return null
        return Request(save != null, text.substring(prefix.range.last + 1).trim().removeSurrounding("\""))
    }
    fun insertionName(raw: String): String? =
        Regex("(?iu)^füge (?:diesen |den )?(?:neuen |letzten )?schritt in (?:meine[n]? |den ablauf )?(.+) ein$")
            .matchEntire(raw.trim())?.groupValues?.get(1)?.trim()?.removeSurrounding("\"")?.takeIf(::validName)

    fun validName(name: String) = name.length in 1..60 && name.none { it.isISOControl() }
    fun matches(names: Collection<String>, name: String) =
        names.filter { LocalWorkflow.normalize(it) == LocalWorkflow.normalize(name) }
    fun verifiedPlan(app: String, resultApp: String, success: Boolean, confirmed: Int, total: Int,
                     commands: String, maxSteps: Int): List<WorkflowStep>? {
        if (!success || app != resultApp || !LocalWorkflow.allowedApp(app)) return null
        val plan = LocalWorkflow.parse(commands, maxSteps) ?: return null
        return plan.takeIf { total == it.size && confirmed == total }
    }
    fun append(app: String, otherApp: String, first: String, second: List<WorkflowStep>,
               maxSteps: Int): String? {
        if (app != otherApp || !LocalWorkflow.allowedApp(app)) return null
        val initial = LocalWorkflow.parse(first, maxSteps) ?: return null
        return insert(app, otherApp, first, second, initial.size, maxSteps)
    }
    fun insert(app: String, otherApp: String, first: String, addition: List<WorkflowStep>,
               position: Int, maxSteps: Int): String? {
        if (app != otherApp || !LocalWorkflow.allowedApp(app) || addition.isEmpty()) return null
        val initial = LocalWorkflow.parse(first, maxSteps) ?: return null
        if (position !in 0..initial.size) return null
        val combined = initial.take(position) + addition + initial.drop(position)
        val commands = WorkflowAiPolicy.commands(combined)
        return commands.takeIf { LocalWorkflow.parse(it, maxSteps) == combined }
    }
}
