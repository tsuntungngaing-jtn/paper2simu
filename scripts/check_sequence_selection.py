"""Offline Java regression. Pass a JDK bin directory, no solver libraries required."""
import sys
from pathlib import Path
import subprocess,tempfile
java=Path(sys.argv[1]).resolve()
source=Path(__file__).with_name("NativeComsol.java").read_text(encoding="utf8")
method=source[source.index("    static String solver("):source.index("    private static SortedMap")]
code="""class SelectionTest {
    static class NativeRecipe {static final String STUDY="std1";}
    record Seq(String study, boolean isAttached) {}
    record Model(String[] main, String[] all) {
        Model study(String tag) {return this;}
        String[] getSolverSequences(String type) {return type.equals("All")? all:main;}
        Seq sol(String tag) {return new Seq(tag.equals("other")?"std2":"std1", !tag.equals("off"));}
    }
""" + method + """
    public static void main(String[] args) {
        String[] none={}; String[] one={"sol1"};String[] many={"sol1","sol2"};
        if(!solver(new Model(none,one)).equals("sol1")) throw new AssertionError();
        if(!solver(new Model(one,none)).equals("sol1")) throw new AssertionError();
        if(!solver(new Model(none,new String[]{"other","off","sol1"})).equals("sol1")) throw new AssertionError();
        for (Model m:new Model[]{new Model(new String[]{"off"},none),new Model(new String[]{"other"},one),
                                 new Model(none,none),new Model(none,many),new Model(many,one),
                                 new Model(none,new String[]{"other","off"})}) {
            try {solver(m);throw new AssertionError();} catch(IllegalStateException expected){}
        }
        System.out.println("9/9 synthetic solver sequence cases passed; no vendor session");
    }
}
"""
with tempfile.TemporaryDirectory() as tmp:
 p=Path(tmp)/"SelectionTest.java";p.write_text(code)
 subprocess.run([java/'javac.exe','-proc:none',p],check=True)
 subprocess.run([java/'java.exe','-cp',tmp,'SelectionTest'],check=True)
