import javax.tools.ToolProvider;
public class Compile {
    public static void main(String[] args) {
        if (ToolProvider.getSystemJavaCompiler() == null) throw new AssertionError("JDK required");
        int status = ToolProvider.getSystemJavaCompiler().run(null, null, null, args);
        if (status != 0) throw new AssertionError("Java compile failed " + status);
    }
}
