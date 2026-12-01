package ch.bob.degirocompanion

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import org.json.JSONObject

/** App-private durable journal. No network transmission, no broker actions. */
internal class LocalOrderReviewLedger(context: Context) :
    SQLiteOpenHelper(context.applicationContext,"order_review.db",null,1), OrderReviewLedger {
    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE reservations (order_id TEXT PRIMARY KEY NOT NULL)")
        db.execSQL("CREATE TABLE audit (seq INTEGER PRIMARY KEY AUTOINCREMENT, at_ms INTEGER NOT NULL, order_id TEXT NOT NULL, snapshot_id TEXT, result TEXT NOT NULL, reason TEXT NOT NULL, expected TEXT NOT NULL, observed TEXT)")
    }
    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        error("Order review database migration required")
    }
    override fun reserveOnce(orderId: String): Boolean {
        require(orderId.isNotBlank())
        return writableDatabase.insertWithOnConflict("reservations",null,ContentValues().apply {
            put("order_id",orderId)
        },SQLiteDatabase.CONFLICT_IGNORE) != -1L
    }
    private fun json(v: OrderReviewValues): String = JSONObject().apply {
        put("isin",v.isin); put("side",v.side); put("quantity",v.quantity); put("type",v.type)
        put("limit_minor",v.limitMinor); put("quote_minor",v.quoteMinor); put("currency",v.currency)
        put("validity",v.validity); put("venue",v.venue); put("fee_minor",v.feeMinor)
        put("total_minor",v.totalMinor); put("available_minor",v.availableMinor); put("day_used_minor",v.dayUsedMinor)
    }.toString()
    override fun audit(event: OrderReviewAudit) {
        writableDatabase.insertOrThrow("audit",null,ContentValues().apply {
            put("at_ms",event.atEpochMs); put("order_id",event.orderId)
            put("snapshot_id",event.snapshotId); put("result",event.result); put("reason",event.reason)
            put("expected",json(event.expected)); put("observed",event.observed?.let(::json))
        })
    }
}
