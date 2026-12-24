package ch.bob.degirocompanion;

/** Fixed synthetic fixture only. This is not an order or a reusable approval. */
final class OwnerOfflineBudgetProtocol {
 static final String ACTION="ch.bob.handy.OWNER_OFFLINE_BUDGET_V1";
 static final String FIXTURE="500/1/407";
 static final String CASE="case", ID="owner_offline_test_id", ISSUED="owner_offline_issued_ms";
 static final String OUTCOME="outcome", LABEL="observed_label", COUNT="click_count", LOCAL="local_only";
 static final long MAX_AGE_MS=30_000L;
 private OwnerOfflineBudgetProtocol(){}
 static boolean valid(String fixture,String id,long issued,long now,long lastAccepted){
  return FIXTURE.equals(fixture)&&id!=null&&id.matches("[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
   &&issued>0&&issued>lastAccepted&&now>=issued&&now-issued<=MAX_AGE_MS;
 }
 static boolean receipt(String expected,String actual,String outcome,String label,int clicks,boolean local){
  return expected!=null&&expected.equals(actual)&&"LOCAL_CLICK_OK".equals(outcome)
   &&"Bestätigen".equals(label)&&clicks==1&&local;
 }
}
