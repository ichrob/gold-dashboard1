package ch.bob.degirocompanion
import org.junit.Assert.*
import org.junit.Test
class WorkflowTreeTest {
    private class Node(val name: String, val children: List<Node> = emptyList())
    private fun read(node: Node) = WorkflowTree.read(node,{ it.children.size },{ n,i -> n.children[i] })
    @Test fun handlesWideAndDeepTreesBeyondOldLimits() {
        val wide = Node("root",(0..499).map { Node("$it") })
        assertEquals(501,read(wide).nodes.size)
        assertEquals("499",read(wide).nodes.last().name)
        var deep = Node("leaf")
        repeat(60) { deep = Node("parent",listOf(deep)) }
        assertEquals(61,read(deep).nodes.size)
        assertEquals("leaf",read(deep).nodes.last().name)
    }
    @Test fun recordsParentsFromTheSameTraversalAndOnlyBridgesInertHiddenNodes() {
        val tree=read(Node("root",listOf(Node("hidden",listOf(Node("tab"),Node("caption"))),Node("sibling"))))
        assertEquals(listOf("root","hidden","tab","caption","sibling"),tree.nodes.map { it.name })
        assertEquals(listOf(-1,0,1,1,0),tree.parents)
        val visible=listOf(0,2,3,4)
        assertEquals(listOf(-1,0,0,0),WorkflowTree.visibleParents(tree.parents,visible) { it==1 })
        assertEquals(listOf(-1,-2,-2,0),WorkflowTree.visibleParents(tree.parents,visible) { false })
        assertEquals(listOf(-1,0,1,1,0),WorkflowTree.visibleParents(tree.parents,listOf(0,1,2,3,4)) { false })
        assertEquals(listOf(-2,-2),WorkflowTree.visibleParents(listOf(-1,1),listOf(0,1)) { true })
        assertEquals(listOf(-2,-2),WorkflowTree.visibleParents(tree.parents,listOf(2,2)) { true })
    }

    @Test fun retriesTransientTreeChangesOnlyWithinTheOwnerStartedFavoritesTest() {
        assertEquals(350L, WorkflowTree.retryDelay("CHANGED", false, true))
        assertEquals(1000L, WorkflowTree.retryDelay("CHANGED", true, true))
        assertNull(WorkflowTree.retryDelay("CHANGED", true, false))
        assertNull(WorkflowTree.retryDelay("NODE_LIMIT", true, true))
        assertNull(WorkflowTree.retryDelay("", false, true))
    }
    @Test fun limitsNeverReturnAnActionablePartialTree() {
        val branch = Node("branch",(1..1000).map { Node("leaf") })
        val over = read(Node("root",List(5) { branch }))
        assertEquals("NODE_LIMIT",over.error); assertTrue(over.nodes.isEmpty())
        assertEquals("CHILD_LIMIT",read(Node("root",List(1025) { Node("leaf") })).error)
        var deep = Node("leaf")
        repeat(82) { deep = Node("parent",listOf(deep)) }
        assertEquals("DEPTH_LIMIT",read(deep).error)
        val changing = WorkflowTree.read(Node("root"),{ 1 },{ _,_ -> null })
        assertEquals("CHANGED",changing.error); assertTrue(changing.nodes.isEmpty())
    }
    @Test fun preservesOrderAndInspectsTailAfterOldFourHundredNodeCutoff() {
        val tree = read(Node("root",List(500) { Node("ordinary") }+Node("Fingerabdruck")))
        assertTrue(tree.complete)
        assertEquals("Fingerabdruck",tree.nodes.last().name)
        assertTrue(LocalWorkflow.protected(WorkflowFrame("org.fixture.app",1,tree.nodes.map { WorkflowNode(it.name,"",false,false) })))
    }
}
