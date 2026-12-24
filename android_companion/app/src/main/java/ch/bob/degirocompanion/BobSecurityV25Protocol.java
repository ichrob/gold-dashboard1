package ch.bob.degirocompanion;
/** Strict, bounded, single-purpose protocol. No generic commands or credentials. */
public final class BobSecurityV25Protocol {
 public static final String ACTION="ch.bob.owner.SECURITY_V25", EXTRA="security_v25", RESULT="security_v25_result";
 public static final int AUTH_READ=1, LOCAL_AI=2, ADMIN_LOCK=4, PRACTICE_LOCK=8, DEFAULT=AUTH_READ;
 public static final int MAX_REV=1000000000;
 public static final class State {
  public final int rev,bits,previous;
  public State(int r,int b,int p){require(r>=0&&r<=MAX_REV&&valid(b)&&(r==0?(p==-1&&b==DEFAULT):valid(p)&&p!=b));rev=r;bits=b;previous=p;}
  public String encode(){return rev+"|"+bits+"|"+previous;}
  public boolean equalsState(State s){return s!=null&&rev==s.rev&&bits==s.bits&&previous==s.previous;}
 }
 public static final class Message {
  public final String id,mode; public final State expected;
  public final int desired;
  Message(String i,String m,State e,int d){id=i;mode=m;expected=e;desired=d;}
 }
 public static boolean valid(int b){return b>=0&&b<=15;}
 static void require(boolean ok){if(!ok)throw new IllegalArgumentException("Invalid security V25 protocol");}
 public static State initial(){return new State(0,DEFAULT,-1);}
 public static boolean enabled(int b,int flag){require(valid(b));return (b&flag)!=0;}
 static int integer(String s){require(s!=null&&s.matches("-1|0|[1-9][0-9]{0,9}"));return Integer.parseInt(s);}
 public static State decode(String raw){require(raw!=null&&raw.length()<=30);String[] a=raw.split("\\|",-1);require(a.length==3);return new State(integer(a[0]),integer(a[1]),integer(a[2]));}
 static String prefix(String id){require(id!=null&&id.matches("[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}"));return "BOBSEC25|"+id+"|";}
 public static String read(String id){return prefix(id)+"read";}
 public static String change(String id,State old,int next){require(old!=null&&valid(next));return prefix(id)+"set|"+old.encode()+"|"+next;}
 public static String restore(String id,State old){require(old!=null&&old.previous>=0);return prefix(id)+"restore|"+old.encode();}
 public static String result(String id,State s){return prefix(id)+"ok|"+s.encode();}
 public static Message parse(String raw){require(raw!=null&&raw.length()<=150);String[] a=raw.split("\\|",-1);require(a.length>=3&&"BOBSEC25".equals(a[0]));prefix(a[1]);String mode=a[2];
  if("read".equals(mode)){require(a.length==3);return new Message(a[1],mode,null,-1);}
  require(("set".equals(mode)&&a.length==7)||(("restore".equals(mode)||"ok".equals(mode))&&a.length==6));
  State s=new State(integer(a[3]),integer(a[4]),integer(a[5]));int d="set".equals(mode)?integer(a[6]):"restore".equals(mode)?s.previous:-1;
  require("ok".equals(mode)||valid(d));return new Message(a[1],mode,s,d);
 }
 public static State next(State current,Message q,boolean caller,boolean deviceAuth,boolean confirmed){
  require(caller&&deviceAuth&&confirmed&&current!=null&&q!=null&&("set".equals(q.mode)||"restore".equals(q.mode))&&current.equalsState(q.expected)&&current.rev<MAX_REV&&valid(q.desired)&&q.desired!=current.bits);
  require(!enabled(current.bits,ADMIN_LOCK)||(current.bits^q.desired)==ADMIN_LOCK);
  return new State(current.rev+1,q.desired,current.bits);
 }
 public static State verify(Message request,String raw){Message a=parse(raw);require(request!=null&&"ok".equals(a.mode)&&request.id.equals(a.id));
  if(!"read".equals(request.mode))require(next(request.expected,request,true,true,true).equalsState(a.expected));return a.expected;
 }
}
