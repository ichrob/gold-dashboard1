package ch.bob.degirocompanion

/** Fully inspect larger app trees without recursion or executing against a truncated snapshot. */
internal object WorkflowTree {
    const val MAX_NODES = 4096
    const val MAX_DEPTH = 80
    const val MAX_CHILDREN = 1024
    data class Result<T>(val nodes: List<T>, val error: String = "", val parents:List<Int> = emptyList()) {
        val complete get() = error.isEmpty()
    }
    private data class Pending<T>(val node:T,val depth:Int,val parent:Int)
    // Derive relationships from the SAME completed traversal, never from a
    // second getParent() query or equality of independently obtained nodes.
    // A non-visible intermediate can be crossed only if independently inert.
    const val UNKNOWN_PARENT = -2
    fun visibleParents(parents:List<Int>,visible:List<Int>,bridge:(Int)->Boolean):List<Int> {
        if (visible.any { it !in parents.indices } || visible.zipWithNext().any { (a,b)->a>=b } ||
            parents.indices.any { i -> if (i==0) parents[i]!=-1 else parents[i] !in 0 until i })
            return List(visible.size) { UNKNOWN_PARENT }
        val indices=visible.withIndex().associate { it.value to it.index }
        return visible.map { full ->
            var parent=parents[full]
            while (parent>=0 && parent !in indices) {
                if (!bridge(parent)) { parent=UNKNOWN_PARENT; break }
                parent=parents[parent]
            }
            if(parent<0) parent else indices[parent] ?: UNKNOWN_PARENT
        }
    }
    fun <T : Any> read(root: T, childCount: (T) -> Int, child: (T, Int) -> T?): Result<T> {
        val nodes = mutableListOf<T>()
        val parents=mutableListOf<Int>()
        val pending = java.util.ArrayDeque<Pending<T>>()
        pending.addLast(Pending(root,0,-1))
        while (pending.isNotEmpty()) {
            val (node,depth,parent) = pending.removeLast()
            if (depth > MAX_DEPTH) return Result(emptyList(),"DEPTH_LIMIT")
            val count = childCount(node)
            if (count !in 0..MAX_CHILDREN) return Result(emptyList(),"CHILD_LIMIT")
            if (nodes.size + pending.size + 1 + count > MAX_NODES) return Result(emptyList(),"NODE_LIMIT")
            val index=nodes.size
            nodes.add(node)
            parents.add(parent)
            // Reverse push retains the same preorder as the previous recursive reader.
            for (i in count - 1 downTo 0) {
                val next = child(node,i) ?: return Result(emptyList(),"CHANGED")
                pending.addLast(Pending(next,depth+1,index))
            }
        }
        return Result(nodes,parents=parents)
    }
    fun retryDelay(error: String, refreshed: Boolean, favoritesTest: Boolean): Long? = when {
        error.isEmpty() -> null
        !refreshed -> 350L
        favoritesTest && error == "CHANGED" -> 1000L
        else -> null
    }

    fun explanation(error: String) = when(error) {
        "DEPTH_LIMIT" -> "Ansicht zu tief verschachtelt (mehr als $MAX_DEPTH Ebenen)"
        "CHILD_LIMIT" -> "Ansicht hat zu viele direkte Unterelemente (mehr als $MAX_CHILDREN)"
        "NODE_LIMIT" -> "Ansicht hat mehr als $MAX_NODES Elemente"
        else -> "Ansicht hat sich beim Lesen verändert"
    }
}
