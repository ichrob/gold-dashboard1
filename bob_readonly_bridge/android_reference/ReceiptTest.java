import java.nio.file.*;
import java.nio.charset.StandardCharsets;
final class ReceiptTest {
    private static int passed=0;
    static void yes(boolean b){if(!b)throw new AssertionError();passed++;}
    static void reject(String s,long now){try{V3ReadReceipt.parse(s.getBytes(StandardCharsets.US_ASCII),now);throw new AssertionError("accepted invalid input");}catch(IllegalArgumentException good){passed++;}}
    public static void main(String[] args)throws Exception{
        String s=Files.readString(Paths.get(args[0]),StandardCharsets.US_ASCII);
        long now=Long.parseLong(args[1]);
        V3ReadReceipt r=V3ReadReceipt.parse(s.getBytes(StandardCharsets.US_ASCII),now);
        yes(r.productCount()==1);
        yes(r.orderCount()==1);
        yes(r.orderReadRecent(now));
        yes(!r.orderReadRecent(now+4500001L));
        yes(r.display(now).contains("Keine Broker-Ausführung unabhängig verifiziert"));
        yes(r.display(now).contains("keine aktuelle Kursaussage"));
        reject(s.replace("/3","/2"),now);
        reject(s.replace("scope=READ_ONLY_OBSERVATIONS","scope=TRADE"),now);
        reject(s.replace("canSubmitOrder=false","canSubmitOrder=true"),now);
        reject(s.replace("providerFreshnessVerified=false","providerFreshnessVerified=true"),now);
        reject(s.replace("realOrdersCreated=0","realOrdersCreated=1"),now);
        reject(s.replace("brokerExecutionVerified=0","brokerExecutionVerified=1"),now);
        reject(s.replace("brokerExecutableProducts=0","brokerExecutableProducts=1"),now);
        reject(s+"isin=PRIVATE\n",now);
        reject(s.replace("warningCount=0","warningCount=-1"),now);
        reject(s.replace("REPORTED_EXECUTED=1","REPORTED_EXECUTED=1001"),now);
        reject(s.replace("REPORTED_PARTIAL=0","REPORTED_PARTIAL=1000"),now);
        reject(s.replace("REPORTED_EXECUTED=1","REPORTED_EXECUTED=01"),now);
        reject(s.replace("REPORTED_EXECUTED=1","REPORTED_EXECUTED=NaN"),now);
        reject(s.replace("REPORTED_EXECUTED=1","REPORTED_EXECUTED=1\nREPORTED_EXECUTED=1"),now);
        reject(s.replace("warningCount=0","warningCount=1<script>"),now);
        reject(s,now-1);
        reject(s.replace("auditAtMs="+now,"auditAtMs="+(now+1)),now);
        reject(s.replace("snapshotAtMs="+now,"snapshotAtMs=1"),now);
        reject(s.substring(0,s.length()-1),now);
        reject("a".repeat(5000),now);
        System.out.println("Android shared Java parser: "+passed+"/"+passed+" cases PASS");
    }
}
