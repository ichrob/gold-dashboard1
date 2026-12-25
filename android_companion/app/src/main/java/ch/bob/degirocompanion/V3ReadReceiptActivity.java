package ch.bob.degirocompanion;

// Read-only explicit, local document import. No broker, network, or socket methods.
import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;

public final class V3ReadReceiptActivity extends Activity {
    private static final int PICK=7353;
    private TextView status;
    private V3ReadReceipt receipt;
    private int generation=0;
    @Override public void onCreate(Bundle state){
        super.onCreate(state);
        LinearLayout list=new LinearLayout(this);list.setOrientation(LinearLayout.VERTICAL);list.setPadding(24,24,24,24);
        ScrollView scroll=new ScrollView(this);scroll.setFillViewport(true);scroll.addView(list);
        TextView title=new TextView(this);title.setTextSize(22);title.setText("Bob V3 · Lesediagnose");list.addView(title);
        status=new TextView(this);status.setTextSize(16);status.setTextIsSelectable(true);status.setText("Noch kein V3-Lesebeleg importiert. Nur private, von Bob erzeugte Beobachtungsdateien auswählen. Keine automatische Broker-Verbindung.");list.addView(status);
        Button pick=new Button(this);pick.setAllCaps(false);pick.setText("Privaten V3-Lesebeleg öffnen");list.addView(pick);
        pick.setOnClickListener(v->{try{Intent i=new Intent(Intent.ACTION_OPEN_DOCUMENT);i.addCategory(Intent.CATEGORY_OPENABLE);i.setType("text/plain");i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);startActivityForResult(i,PICK);}catch(RuntimeException e){receipt=null;status.setText("Dateiauswahl nicht verfügbar.");}});
        Button close=new Button(this);close.setAllCaps(false);close.setText("Schliessen");close.setOnClickListener(v->finish());list.addView(close);
        setContentView(scroll);
    }
    @Override protected void onResume(){super.onResume();if(receipt!=null&&status!=null)status.setText(receipt.display(System.currentTimeMillis()));}
    @Override protected void onActivityResult(int request,int result,Intent data){
        super.onActivityResult(request,result,data);if(request!=PICK||result!=RESULT_OK)return;
        receipt=null;
        final int token=++generation;
        if(data==null||data.getData()==null||!"content".equals(data.getData().getScheme())){status.setText("Kein gültiger Dokumentbeleg.");return;}
        final android.net.Uri uri=data.getData();
        status.setText("Lesebeleg wird geprüft …");
        new Thread(()->{
            V3ReadReceipt parsed=null;
            try(InputStream in=getContentResolver().openInputStream(uri)){
                if(in==null)throw new IllegalArgumentException("input");
                ByteArrayOutputStream out=new ByteArrayOutputStream();byte[] buf=new byte[512];int n;
                while((n=in.read(buf))!=-1){if(n==0)throw new IllegalArgumentException("empty read");if(out.size()+n>V3ReadReceipt.MAX_BYTES)throw new IllegalArgumentException("size");out.write(buf,0,n);}
                parsed=V3ReadReceipt.parse(out.toByteArray(),System.currentTimeMillis());
            }catch(Exception ignored){}
            final V3ReadReceipt next=parsed;
            runOnUiThread(()->{if(isFinishing()||isDestroyed()||token!=generation)return;receipt=next;status.setText(next==null?"V3-Lesebeleg abgelehnt: Format, Zeit oder Leseschutz ungültig.":next.display(System.currentTimeMillis()));});
        },"bob-v3-local-import").start();
    }
}
