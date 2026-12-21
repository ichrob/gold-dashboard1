package ch.bob.degirocompanion;
import android.content.Context;
import android.content.SharedPreferences;
public final class BobSecurityV25Store {
 private static final String PREF="bob_security_extra_v25", KEY="state";
 private BobSecurityV25Store(){}
 static SharedPreferences prefs(Context c){return c.getSharedPreferences(PREF,Context.MODE_PRIVATE);}
 static BobSecurityV25Protocol.State read(Context c){
  String s=prefs(c).getString(KEY,null);
  return s==null?BobSecurityV25Protocol.initial():BobSecurityV25Protocol.decode(s);
 }
 // On corrupt state, the two extra restrictions become stricter, not weaker.
 public static boolean localAiOnly(Context c){try{return BobSecurityV25Protocol.enabled(read(c).bits,BobSecurityV25Protocol.LOCAL_AI);}catch(Exception e){return true;}}
 public static boolean practiceLocked(Context c){try{return BobSecurityV25Protocol.enabled(read(c).bits,BobSecurityV25Protocol.PRACTICE_LOCK);}catch(Exception e){return true;}}
 static synchronized BobSecurityV25Protocol.State commit(Context c,BobSecurityV25Protocol.Message q,boolean caller,boolean auth,boolean confirmed){
  SharedPreferences p=prefs(c); BobSecurityV25Protocol.State old=read(c),next=BobSecurityV25Protocol.next(old,q,caller,auth,confirmed);
  if(p.edit().putString(KEY,next.encode()).commit()&&read(c).equalsState(next))return next;
  // Only undo our own attempted write; never overwrite a newer state.
  try{if(next.equalsState(read(c)))p.edit().putString(KEY,old.encode()).commit();}catch(Exception ignored){}
  throw new IllegalStateException("Storage verification failed. Read again.");
 }
}
