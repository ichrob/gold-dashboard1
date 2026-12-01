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
        val prefix = Regex("(?iu)^(?:plane|erstelle einen arbeitsplan für|verbinde|kombiniere)\\s+")
        val match = prefix.find(raw.trim()) ?: return null
        return sequenceGoals(raw.trim().substring(match.range.last + 1))
    }

    fun sequenceGoals(raw: String): List<String> {
        val parts = raw.trim().trimEnd('.', '!')
            .split(Regex("(?iu)\\s*,?\\s*\\b(?:und dann|danach|dann|anschließend)\\b\\s*"))
            .map { it.trim().trimEnd(',').trim() }
        return if (parts.all(::validName)) parts else emptyList()
    }

    data class Module(val name: String, val goal: String, val stages: List<WorkflowRoutines.Stage>)
    data class Composition(val stages: List<WorkflowRoutines.Stage> = emptyList(), val error: String = "")
    /** Routines are flat references; expand them without copying or modifying their source recipes. */
    fun compose(goals: List<String>, modules: List<Module>, current: Map<String, String>): Composition {
        if (goals.size !in 1..12) return Composition(error = "Ein bis zwölf Ziele angeben")
        val stages = mutableListOf<WorkflowRoutines.Stage>()
        for (goal in goals) {
            val candidates = modules.filter { matchesGoal(it.name, it.goal, goal) }
            val match = candidates.singleOrNull() ?: return Composition(error =
                if (candidates.isEmpty()) "Für „$goal“ fehlt ein Ablauf oder eine Routine."
                else "„$goal“ ist mehrdeutig. Bitte den eindeutigen Namen verwenden.")
            if (match.stages.isEmpty() || match.stages.any { current[it.key] != it.fingerprint })
                return Composition(error = "„$goal“ enthält einen geänderten oder fehlenden Ablauf.")
            if (stages.size + match.stages.size > 12)
                return Composition(error = "Der zusammengesetzte Plan überschreitet zwölf Abschnitte.")
            stages.addAll(match.stages)
        }
        return Composition(stages)
    }

    /** A fused draft must round-trip through the original parser; no new action types. */
    fun fuse(app: String, parts: List<Pair<String, String>>, maxSteps: Int): String? {
        if (!LocalWorkflow.allowedApp(app) || parts.size !in 2..12 || parts.any { it.first != app }) return null
        val steps = parts.flatMap { LocalWorkflow.parse(it.second, maxSteps) ?: return null }
        val commands = WorkflowAiPolicy.commands(steps)
        return commands.takeIf { LocalWorkflow.parse(it, maxSteps) == steps }
    }

    fun request(raw: String): Request? {
        val text = raw.trim()
        val save = Regex("(?iu)^speichere (?:den )?letzten (?:auftrag|ablauf) als(?:\\s|$)").find(text)
        val start = Regex("(?iu)^(?:starte|teste) (?:den )?ablauf(?:\\s|$)").find(text)
        val prefix = save ?: start ?: return null
        return Request(save != null, text.substring(prefix.range.last + 1).trim().removeSurrounding("\""))
    }
    data class IntegrationRequest(val target: String, val append: Boolean)
    /** Explicit owner instruction, not arbitrary text from a screen. */
    fun integrationRequest(raw: String): IntegrationRequest? {
        val match = Regex("""(?iu)^speichere\s+(?:das,?\s+was wir gerade entwickelt haben|das gelernte|(?:den |das |die )?(?:letzten|letzte|neuen|neue) (?:auftrag|ablauf|fähigkeit)),?\s+und\s+(integriere|füge|hänge)\s+(?:es|ihn|sie)\s+(?:in|an)\s+(?:(?:die|den|das|meine[n]?)\s+)?(.+)$""")
            .matchEntire(raw.trim().trimEnd('.', '!')) ?: return null
        val verb = match.groupValues[1].lowercase(java.util.Locale.ROOT)
        val target = match.groupValues[2].trim().let {
            when (verb) {
                "füge" -> if (it.endsWith(" ein", true)) it.dropLast(4) else return null
                "hänge" -> if (it.endsWith(" an", true)) it.dropLast(3) else return null
                else -> it
            }
        }.trim().removeSurrounding("\"").takeIf(::validName) ?: return null
        return IntegrationRequest(target, verb == "hänge")
    }

    /** Routine revisions preserve the old routine and immutable stage fingerprints. */
    fun extendRoutine(stages: List<WorkflowRoutines.Stage>, source: WorkflowRoutines.Stage,
                      current: Map<String, String>, position: Int): List<WorkflowRoutines.Stage>? {
        if (stages.size !in 2..11 || position !in 0..stages.size ||
            stages.any { current[it.key] != it.fingerprint } ||
            current[source.key] != source.fingerprint ||
            stages.any { it.key == source.key || it.fingerprint == source.fingerprint }) return null
        return stages.take(position) + source + stages.drop(position)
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
    /** A unique exact result-to-target match suggests a position, never executes or saves. */
    fun suggestedInsertion(original: List<WorkflowStep>, addition: List<WorkflowStep>): Int? {
        val target = addition.firstOrNull()?.target?.let(LocalWorkflow::normalize) ?: return null
        if (target.isBlank()) return null
        return original.mapIndexedNotNull { index, step ->
            val result = if (step.action == WorkflowAction.WAIT) step.target else step.expected
            (index + 1).takeIf { result.isNotBlank() && LocalWorkflow.normalize(result) == target }
        }.singleOrNull()
    }

    /** Only a verified boundary at the end of a stage suggests a routine insertion. */
    fun suggestedRoutineInsertion(stages: List<List<WorkflowStep>>, addition: List<WorkflowStep>): Int? {
        val first = addition.firstOrNull() ?: return null
        return stages.mapIndexedNotNull { index, steps ->
            val last = steps.lastOrNull() ?: return@mapIndexedNotNull null
            (index + 1).takeIf { suggestedInsertion(listOf(last), listOf(first)) == 1 }
        }.singleOrNull()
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
