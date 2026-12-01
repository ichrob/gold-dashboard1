package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class StopLossPrefillPolicyTest {
    private val now = 1_800_000_000_000L
    @Test fun budgetPreviewUsesCheckedQuantityAndEnforcesCap() {
        val raw = "BOB-BUDGET-PREVIEW/1|DE000FB1N0E7|EUR|26|1.90|$now"
        fun parse(value: String) = StopLossDraftCodec.parse(value, now, allowBuyTest=true, allowPreview=true)
        val budget = requireNotNull(parse("$raw|5000"))
        assertTrue(budget.buyLimit && budget.preview)
        assertEquals(26, budget.quantity)
        assertEquals(190L, budget.stopCents)
        assertNull(parse("$raw|4939"))
        assertNull(parse(raw))
        assertNull(parse(raw.replace("BOB-BUDGET-PREVIEW", "BOB-UNIT-PREVIEW")))
        assertNull(StopLossDraftCodec.parse("$raw|5000", now, allowBuyTest=true))
    }
    @Test fun budgetFormValidatesCapAndNeverEnablesPreview() {
        val raw="BOB-BUDGET-FORM/1|DE000FB1N0E7|EUR|26|1.90|$now"
        val draft=requireNotNull(StopLossDraftCodec.parse("$raw|5000",now,true,true))
        assertTrue(draft.buyLimit)
        assertFalse(draft.preview)
        assertEquals(26,draft.quantity)
        assertEquals(5000L,draft.budgetCents)
        assertNull(StopLossDraftCodec.parse("$raw|4939",now,true,true))
        assertNull(StopLossDraftCodec.parse(raw,now,true,true))
        assertNull(StopLossDraftCodec.parse("$raw|5000",now,false,true))
        assertNull(StopLossDraftCodec.parse("$raw|5000",now+300001,true,true))
    }
    @Test fun budgetPreviewRequiresExplicitModeAndEnforcesCap() {
        val raw="BOB-BUDGET-PREVIEW/1|DE000FH0ZH84|EUR|40|1.24|$now"
        val draft=requireNotNull(StopLossDraftCodec.parse("$raw|5000",now,true,true))
        assertTrue(draft.preview && draft.buyLimit)
        assertEquals(40,draft.quantity)
        assertNotNull(StopLossDraftCodec.parse("$raw|4960",now,true,true))
        assertNull(StopLossDraftCodec.parse("$raw|4959",now,true,true))
        assertNull(StopLossDraftCodec.parse("$raw|5000",now,true,false))
        assertNull(StopLossDraftCodec.parse(raw,now,true,true))
        assertNull(StopLossDraftCodec.parse("$raw|5000",now+300001,true,true))
    }
    private val draft = StopLossPrefillDraft("DE000FB0A490",3,2690,now)
    private fun frame(selectedSell:Boolean=true, otherIsin:Boolean=false, modal:Boolean=false,
                      stop:String="", quantity:String="", type:String="Limit"): StopLossPrefillPolicy.Frame {
        val p=StopLossPrefillPolicy
        val n=mutableListOf(
            StopLossPrefillPolicy.Node(if(otherIsin)"DE000FB0A491" else draft.isin),
            StopLossPrefillPolicy.Node("Order platzieren",clickable=true),
            StopLossPrefillPolicy.Node("Kauf",clickable=true,selected=!selectedSell),
            StopLossPrefillPolicy.Node("Verkauf",clickable=true,selected=selectedSell),
            StopLossPrefillPolicy.Node("Finanzrahmen"),
            StopLossPrefillPolicy.Node("Ordertyp"),
            StopLossPrefillPolicy.Node(type,clickable=true)
        )
        if(modal) n.addAll(listOf(StopLossPrefillPolicy.Node("Market",clickable=true),StopLossPrefillPolicy.Node("Stop Loss",clickable=true),StopLossPrefillPolicy.Node("Stop Limit",clickable=true)))
        if(type=="Stop Loss") {
            n.add(StopLossPrefillPolicy.Node("Stop (€)",left=380,top=500,right=600,bottom=525))
            n.add(StopLossPrefillPolicy.Node("",editable=true,input=stop,left=380,top=555,right=620,bottom=600))
            n.add(StopLossPrefillPolicy.Node("Anzahl",left=30,top=650,right=180,bottom=675))
            n.add(StopLossPrefillPolicy.Node("",editable=true,input=quantity,left=30,top=700,right=270,bottom=745))
        }
        return StopLossPrefillPolicy.Frame("nl.degiro.trader",n)
    }
    @Test fun previewRequiresExplicitEntryAndFixedValues() {
        val raw="BOB-PREVIEW/1|DE000SJ4GZ72|EUR|1|1.00|1000"
        assertNull(StopLossDraftCodec.parse(raw,1000,true))
        assertTrue(StopLossDraftCodec.parse(raw,1000,true,true)?.preview==true)
        assertEquals(83L,StopLossDraftCodec.parse(raw.replace("1.00|","0.83|"),1000,true,true)?.stopCents)
        val unit=raw.replace("BOB-PREVIEW","BOB-UNIT-PREVIEW").replace("1.00|","7.55|")
        assertEquals(755L,StopLossDraftCodec.parse(unit,1000,true,true)?.stopCents)
        assertNull(StopLossDraftCodec.parse(unit.replace("|1|","|2|"),1000,true,true))
        for (bad in listOf(raw.replace("1.00|","1.01|"),raw.replace("|1|","|2|")))
            assertNull(StopLossDraftCodec.parse(bad,1000,true,true))
    }
    @Test fun payloadDoesNotAcceptStaleWrongCurrencyOrArbitraryNumbers() {
        val text="BOB-STOP/1|DE000FB0A490|EUR|3|26.90|$now"
        assertEquals(2690L,StopLossDraftCodec.parse(text,now)?.stopCents)
        assertNull(StopLossDraftCodec.parse(text.replace("EUR","CHF"),now))
        assertNull(StopLossDraftCodec.parse(text,now+300_001))
        assertNull(StopLossDraftCodec.parse(text.replace("|3|","|-3|"),now))
        assertNull(StopLossDraftCodec.parse(text.replace("26.90","26.999"),now))
    }
    @Test fun detailMayOpenOnlySellFormForExactIsin() {
        val p=StopLossPrefillPolicy
        val detail=StopLossPrefillPolicy.Frame("nl.degiro.trader",listOf(
            StopLossPrefillPolicy.Node(draft.isin),StopLossPrefillPolicy.Node("Übersicht"),
            StopLossPrefillPolicy.Node("KAUF",clickable=true),StopLossPrefillPolicy.Node("VERKAUF",clickable=true)
        ))
        val allowed=p.decide(StopLossPrefillPolicy.Stage.OPEN_FORM,detail,draft)
        assertEquals(StopLossPrefillPolicy.Kind.CLICK,allowed.kind)
        assertEquals("VERKAUF",detail.nodes[allowed.index].label)
        val buy=draft.copy(buyLimit=true)
        val global=detail.copy(nodes=detail.nodes+StopLossPrefillPolicy.Node("Order platzieren",clickable=true))
        val withGlobal=p.decide(StopLossPrefillPolicy.Stage.OPEN_FORM,global,buy)
        assertEquals(StopLossPrefillPolicy.Kind.CLICK,withGlobal.kind)
        assertEquals("KAUF",global.nodes[withGlobal.index].label)
        val wrongSide=frame(selectedSell=true)
        val switch=p.decide(StopLossPrefillPolicy.Stage.OPEN_FORM,wrongSide,buy)
        assertEquals("Kauf",wrongSide.nodes[switch.index].label)
        assertEquals("KAUF_NICHT_BESTAETIGT",p.decide(switch.next,wrongSide,buy).code)
        val visual=frame(selectedSell=false).let { f->f.copy(nodes=f.nodes.map { it.copy(selected=false) },visualBuy=true) }
        assertEquals(StopLossPrefillPolicy.Kind.ADVANCE,p.decide(StopLossPrefillPolicy.Stage.VERIFY_FORM,visual,buy).kind)
        assertEquals(StopLossPrefillPolicy.Kind.BLOCK,p.decide(StopLossPrefillPolicy.Stage.VERIFY_FORM,frame().copy(visualBuy=true),buy).kind)
        val opening=p.decide(StopLossPrefillPolicy.Stage.OPEN_FORM,detail,buy)
        assertEquals("KAUF",detail.nodes[opening.index].label)
        val sellFrame=frame(selectedSell=false,type="Stop Loss",stop="26,90",quantity="3")
        val buyFrame=sellFrame.copy(nodes=sellFrame.nodes.map {
            when(it.label) {
                "Stop Loss" -> it.copy(label="Limit")
                "Stop (€)" -> it.copy(label="Limit (€)")
                else -> it
            }
        })
        assertEquals(StopLossPrefillPolicy.Kind.DONE,p.decide(StopLossPrefillPolicy.Stage.VERIFY_QUANTITY,buyFrame,buy).kind)
        assertEquals(StopLossPrefillPolicy.Kind.BLOCK,p.decide(StopLossPrefillPolicy.Stage.VERIFY_QUANTITY,sellFrame,buy).kind)
        assertEquals(StopLossPrefillPolicy.Stage.VERIFY_FORM,allowed.next)
        assertEquals(StopLossPrefillPolicy.Kind.ADVANCE,p.decide(StopLossPrefillPolicy.Stage.OPEN_FORM,frame(),draft).kind)
        assertEquals(StopLossPrefillPolicy.Kind.ADVANCE,p.decide(StopLossPrefillPolicy.Stage.VERIFY_FORM,frame(),draft).kind)
        assertEquals(StopLossPrefillPolicy.Kind.BLOCK,p.decide(StopLossPrefillPolicy.Stage.OPEN_FORM,detail.copy(
            nodes=detail.nodes.filterNot { it.label=="Übersicht" }),draft).kind)
        assertEquals(StopLossPrefillPolicy.Kind.BLOCK,p.decide(StopLossPrefillPolicy.Stage.OPEN_FORM,detail.copy(
            nodes=detail.nodes.map { if(it.label==draft.isin) it.copy(label="DE000FB0A491") else it }),draft).kind)
    }
    @Test fun noBuyNoWrongIsinNoLoginNoSubmit() {
        val p=StopLossPrefillPolicy
        assertEquals(StopLossPrefillPolicy.Kind.BLOCK,p.decide(StopLossPrefillPolicy.Stage.ORDER_TYPE,frame(selectedSell=false),draft).kind)
        assertEquals(StopLossPrefillPolicy.Kind.BLOCK,p.decide(StopLossPrefillPolicy.Stage.ORDER_TYPE,frame(otherIsin=true),draft).kind)
        val passwordFrame=frame().copy(nodes=frame().nodes+StopLossPrefillPolicy.Node("PIN eingeben"))
        assertEquals(StopLossPrefillPolicy.Kind.BLOCK,p.decide(StopLossPrefillPolicy.Stage.ORDER_TYPE,passwordFrame,draft).kind)
        assertEquals(StopLossPrefillPolicy.Kind.BLOCK,p.decide(StopLossPrefillPolicy.Stage.ORDER_TYPE,frame().copy(app="com.example.other"),draft).kind)
    }
    @Test fun wholeEuroReadbackRemainsValidThroughQuantityVerification() {
        val plan=draft.copy(stopCents=100,buyLimit=true,quantity=1)
        fun decision(price:String,stage:StopLossPrefillPolicy.Stage):StopLossPrefillPolicy.Kind {
            val f=frame(selectedSell=false,type="Stop Loss",stop=price,quantity="1")
            val buy=f.copy(nodes=f.nodes.map { when(it.label) {
                "Stop Loss" -> it.copy(label="Limit")
                "Stop (€)" -> it.copy(label="Limit (€)")
                else -> it
            } })
            return StopLossPrefillPolicy.decide(stage,buy,plan).kind
        }
        for(price in listOf("1","1,0","€ 1,00","1.00")) {
            assertEquals(StopLossPrefillPolicy.Kind.ADVANCE,decision(price,StopLossPrefillPolicy.Stage.VERIFY_STOP))
            assertEquals(StopLossPrefillPolicy.Kind.WRITE,decision(price,StopLossPrefillPolicy.Stage.WRITE_QUANTITY))
            assertEquals(StopLossPrefillPolicy.Kind.DONE,decision(price,StopLossPrefillPolicy.Stage.VERIFY_QUANTITY))
        }
        for(price in listOf("","0","1,01","100","1.000","1 CHF"))
            assertEquals(StopLossPrefillPolicy.Kind.BLOCK,decision(price,StopLossPrefillPolicy.Stage.VERIFY_STOP))
    }
    @Test fun orderTypeAndFieldsOnly() {
        val p=StopLossPrefillPolicy
        assertEquals(StopLossPrefillPolicy.Kind.CLICK,p.decide(StopLossPrefillPolicy.Stage.ORDER_TYPE,frame(),draft).kind)
        val option=p.decide(StopLossPrefillPolicy.Stage.CHOOSE_STOP,frame(modal=true),draft)
        assertEquals(StopLossPrefillPolicy.Kind.CLICK,option.kind)
        assertEquals("Stop Loss",frame(modal=true).nodes[option.index].label)
        val stop=p.decide(StopLossPrefillPolicy.Stage.WRITE_STOP,frame(type="Stop Loss"),draft)
        assertEquals(StopLossPrefillPolicy.Kind.WRITE,stop.kind)
        assertEquals("26,90",stop.text)
        assertEquals(StopLossPrefillPolicy.Kind.ADVANCE,p.decide(StopLossPrefillPolicy.Stage.VERIFY_STOP,frame(type="Stop Loss",stop="26,90"),draft).kind)
        val qty=p.decide(StopLossPrefillPolicy.Stage.WRITE_QUANTITY,frame(type="Stop Loss",stop="26,90"),draft)
        assertEquals(StopLossPrefillPolicy.Kind.WRITE,qty.kind)
        assertEquals("3",qty.text)
        assertEquals(StopLossPrefillPolicy.Kind.DONE,p.decide(StopLossPrefillPolicy.Stage.VERIFY_QUANTITY,frame(type="Stop Loss",stop="26,90",quantity="3"),draft).kind)
        assertEquals(StopLossPrefillPolicy.Kind.BLOCK,p.decide(StopLossPrefillPolicy.Stage.VERIFY_QUANTITY,frame(type="Stop Loss",stop="26,90",quantity="2"),draft).kind)
    }
}
