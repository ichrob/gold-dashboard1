package ch.bob.degirocompanion;
/** Data-only protocol: a single optional display annotation. */
public final class BobUiProtocol {
 public static final String ACTION="ch.bob.securitycontrol.DISPLAY_V1", EXTRA="ch.bob.securitycontrol.DISPLAY_REQUEST_V1", RESULT="ch.bob.securitycontrol.DISPLAY_RESULT_V1", PREFIX="BOBUI1|";
 public static final String PACKAGE="ch.bob.degirocompanion.stable";
 public static final class Message {public final String id,mode; public final int revision;public final boolean show;Message(String i,String m,int r,boolean b){id=i;mode=m;revision=r;show=b;}}
 public static String id(String s){if(s==null||!s.matches("[A-Za-z0-9_-]{8,100}"))throw new IllegalArgumentException("id");return s;}
 private static int rev(String s){if(!s.matches("0|[1-9][0-9]{0,8}"))throw new IllegalArgumentException("revision");return Integer.parseInt(s);}
 public static String read(String i){return PREFIX+id(i)+"|read";}
 public static String set(String i,int r,boolean b){if(r<0||r>=999999999)throw new IllegalArgumentException("revision");return PREFIX+id(i)+"|set|"+r+"|"+(b?"1":"0");}
 public static String result(String i,int r,boolean b){if(r<0||r>999999999)throw new IllegalArgumentException("revision");return PREFIX+id(i)+"|ok|"+r+"|"+(b?"1":"0");}
 public static Message parse(String raw){
  if(raw==null||raw.length()>150||!raw.startsWith(PREFIX))throw new IllegalArgumentException("wire");
  String[] a=raw.substring(PREFIX.length()).split("\\|",-1);String i=id(a[0]);
  if(a.length==2&&"read".equals(a[1]))return new Message(i,"read",-1,false);
  if(a.length!=4||!("set".equals(a[1])||"ok".equals(a[1]))||!("0".equals(a[3])||"1".equals(a[3])))throw new IllegalArgumentException("fields");
  int r=rev(a[2]);if("set".equals(a[1])&&r>=999999999)throw new IllegalArgumentException("revision");
  return new Message(i,a[1],r,"1".equals(a[3]));
 }
 public static Message verify(Message q,String wire){Message a=parse(wire);if(!"ok".equals(a.mode)||!q.id.equals(a.id)||("set".equals(q.mode)&&(a.revision!=q.revision+1||a.show!=q.show)))throw new IllegalArgumentException("reply");return a;}
 private BobUiProtocol(){}
}
