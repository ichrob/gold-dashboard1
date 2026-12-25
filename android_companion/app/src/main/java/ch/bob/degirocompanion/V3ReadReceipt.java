package ch.bob.degirocompanion;

// Shared pure Java reader. Imported evidence is never authorization or live broker proof.
import java.nio.charset.StandardCharsets;
import java.util.Date;
import java.text.SimpleDateFormat;
import java.util.Locale;
import java.util.TimeZone;
final class V3ReadReceipt {
    static final int MAX_BYTES=4096;
    private static final String[] KEYS={"checkedAtMs","snapshotAtMs","auditAtMs","orderReadAtMs",
        "EXCLUDED_OR_TERMINATED","CONFLICT","CURRENCY_MISSING","NO_TIMESTAMPED_REFERENCE_PAIR","FRESH_REFERENCE_ONLY","STALE_OR_FUTURE_REFERENCE_ONLY",
        "REPORTED_EXECUTED","REPORTED_PARTIAL","REPORTED_TERMINAL","REPORTED_OPEN","UNKNOWN","warningCount",
        "brokerExecutionVerified","brokerExecutableProducts","realOrdersCreated","canSubmitOrder","providerFreshnessVerified"};
    private final long[] numbers;
    private V3ReadReceipt(long[] n){numbers=n.clone();}
    static V3ReadReceipt parse(byte[] raw,long now){
        if(raw==null||raw.length==0||raw.length>MAX_BYTES)throw new IllegalArgumentException("size");
        for(byte b:raw)if((b<32&&b!=10)||b>126)throw new IllegalArgumentException("ascii");
        String[] lines=new String(raw,StandardCharsets.US_ASCII).split("\n",-1);
        if(lines.length!=KEYS.length+3||!lines[0].equals("BOB-READONLY-MONITOR/3")||!lines[1].equals("scope=READ_ONLY_OBSERVATIONS")||!lines[lines.length-1].isEmpty())throw new IllegalArgumentException("schema");
        long[] n=new long[19];
        for(int i=0;i<KEYS.length;i++){
            String prefix=KEYS[i]+"=";
            if(!lines[i+2].startsWith(prefix))throw new IllegalArgumentException("key");
            String value=lines[i+2].substring(prefix.length());
            if(i>=19){if(!value.equals("false"))throw new IllegalArgumentException("boundary");continue;}
            if(!value.matches("0|[1-9][0-9]{0,15}"))throw new IllegalArgumentException("numeric");
            n[i]=Long.parseLong(value);
            if(i<4){if(n[i]<=0||n[i]>now)throw new IllegalArgumentException("time");}
            else if(i<=14&&n[i]>1000)throw new IllegalArgumentException("count");
            else if(i==15&&n[i]>10000)throw new IllegalArgumentException("warnings");
            else if(i>=16&&n[i]!=0)throw new IllegalArgumentException("boundary");
        }
        if(n[2]>n[1]||n[3]>n[1]||n[1]>n[0])throw new IllegalArgumentException("chronology");
        if(sum(n,4,10)>1000||sum(n,10,15)>1000)throw new IllegalArgumentException("coverage");
        return new V3ReadReceipt(n);
    }
    static long sum(long[] values,int from,int until){long n=0;for(int i=from;i<until;i++)n+=values[i];return n;}
    int productCount(){return (int)sum(numbers,4,10);}
    int orderCount(){return (int)sum(numbers,10,15);}
    boolean orderReadRecent(long now){return now>=numbers[3]&&now-numbers[3]<=4500000L;}
    boolean importedCheckRecent(long now){return now>=numbers[0]&&now-numbers[0]<=4500000L;}
    private static String at(long value){
        SimpleDateFormat f=new SimpleDateFormat("dd.MM.yyyy HH:mm:ss z",Locale.GERMAN);
        f.setTimeZone(TimeZone.getTimeZone("Europe/Zurich"));return f.format(new Date(value));
    }
    String display(long now){
        return "V3 · Importierter Lesebeleg (Herkunft nicht unabhängig authentifiziert)\n"+
            "Prüfung: "+at(numbers[0])+"\nSnapshot: "+at(numbers[1])+"\nProduktaudit: "+at(numbers[2])+"\nOrderabruf: "+at(numbers[3])+
             "\nAbrufalter beim Anzeigen: "+(orderReadRecent(now)?"innerhalb 75 min":"veraltet / Uhrzeit nicht plausibel")+
            "\nProdukte: "+productCount()+"\nAusgeschlossen/beendet: "+numbers[4]+"\nKonflikte: "+numbers[5]+"\nWährung fehlt: "+numbers[6]+
            "\nZeitgestempeltes Referenzpaar fehlt: "+numbers[7]+"\nBei V3-Prüfung frische Referenzen: "+numbers[8]+" (keine aktuelle Kursaussage)"+
            "\nVeraltete/zeitlich unplausible Referenzen: "+numbers[9]+
            "\nGemeldete Orders: "+orderCount()+"\nAusgeführt gemeldet: "+numbers[10]+"\nTeilfüllung gemeldet: "+numbers[11]+
            "\nTerminal gemeldet: "+numbers[12]+"\nOffen gemeldet: "+numbers[13]+"\nUnbekannt: "+numbers[14]+
            "\nHinweise: "+numbers[15]+"\n\nKeine Broker-Ausführung unabhängig verifiziert. Keine Orderfunktion. Kein Livekursnachweis. Keine automatische Kontoverbindung.";
    }
}
