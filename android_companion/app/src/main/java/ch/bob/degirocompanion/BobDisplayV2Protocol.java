package ch.bob.degirocompanion;
public final class BobDisplayV2Protocol {
 public static final String ACTION="ch.bob.owner.DISPLAY_V2", EXTRA="display_v2", RESULT="display_v2_result";
 public static final class Message {
  public final String id,mode,format,size; public final int rev;
  Message(String i,String m,int r,String f,String s){id=i;mode=m;rev=r;format=f;size=s;}
 }
 public static boolean values(String f,String s){return ("full".equals(f)||"date".equals(f)||"time".equals(f))&&("normal".equals(s)||"large".equals(s)||"xlarge".equals(s));}
 private static void require(boolean b){if(!b)throw new IllegalArgumentException("Invalid display V2 protocol");}
 private static String prefix(String id){require(id!=null&&id.matches("[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}"));return "BOBUI2|"+id+"|";}
 public static String read(String id){return prefix(id)+"read";}
 private static String write(String id,String mode,int rev,String f,String s){require(rev>=0&&rev<=1000000000&&values(f,s));return prefix(id)+mode+"|"+rev+"|"+f+"|"+s;}
 public static String set(String id,int rev,String f,String s){require(rev<1000000000);return write(id,"set",rev,f,s);}
 public static String result(String id,int rev,String f,String s){return write(id,"ok",rev,f,s);}
 public static Message parse(String raw){require(raw!=null&&raw.length()<=120);String[] p=raw.split("\\|",-1);require(p.length>=3&&"BOBUI2".equals(p[0]));prefix(p[1]);if("read".equals(p[2])){require(p.length==3);return new Message(p[1],p[2],-1,null,null);}
  require(p.length==6&&("set".equals(p[2])||"ok".equals(p[2]))&&p[3].matches("0|[1-9][0-9]{0,9}")&&values(p[4],p[5]));int r=Integer.parseInt(p[3]);require(r<=1000000000&&(!"set".equals(p[2])||r<1000000000));return new Message(p[1],p[2],r,p[4],p[5]);}
 public static Message verify(Message q,String raw){Message a=parse(raw);require(q!=null&&"ok".equals(a.mode)&&q.id.equals(a.id)&&("read".equals(q.mode)||("set".equals(q.mode)&&a.rev==q.rev+1&&q.format.equals(a.format)&&q.size.equals(a.size))));return a;}
}
