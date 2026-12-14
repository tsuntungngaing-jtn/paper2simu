import com.comsol.model.Model;
import com.comsol.model.util.ModelUtil;
import java.util.Arrays;

/**
 * COMSOL Java API calls for an already authorized, exclusively owned model.
 * No server startup, attachment, solve, or filesystem access from main().
 * The enrolled host controls model identity, persistence and resource lifetime.
 */
public final class EditableMph {
    private EditableMph() {}

    public static void main(String[] args) throws Exception {
        if (args.length != 0) throw new IllegalArgumentException("probe only");
        Class<?> util = Class.forName("com.comsol.model.util.ModelUtil", false,
                                      EditableMph.class.getClassLoader());
        System.out.println(util.getMethod("loadCopy", String.class, String.class));
        System.out.println(Model.class.getMethod("save", String.class));
        System.out.println("COMSOL_JAVA_API_LINKED_NO_SESSION");
    }

    // Only for a newly allocated test model, never a user's existing document.
    public static void buildFixture(Model m) {
        if (m.component().tags().length != 0 || m.param().varnames().length != 0)
            throw new IllegalArgumentException("fresh model required");
        m.param().set("p2s_width", "100[mm]");
        m.component().create("comp1", true);
        m.component("comp1").geom().create("geom1", 2);
        var g = m.component("comp1").geom("geom1");
        g.lengthUnit("mm");
        g.create("r1", "Rectangle");
        g.feature("r1").set("size", new String[]{"p2s_width", "50[mm]"});
        g.run();
        verifyFixture(m, "100[mm]", "50[mm]");
    }

    public static void verifyFixture(Model m, String width, String height) {
        var g = m.component("comp1").geom("geom1");
        if (!width.equals(m.param().get("p2s_width"))
                || !"Rectangle".equals(g.feature("r1").getType())
                || !Arrays.equals(g.feature("r1").getStringArray("size"),
                                  new String[]{"p2s_width", height}))
            throw new IllegalStateException("original parameter or rectangle differs");
    }

    // Invoke only on a separately admitted copy reopened from the original MPH.
    public static void reviseFixture(Model copy) {
        verifyFixture(copy, "100[mm]", "50[mm]");
        var g = copy.component("comp1").geom("geom1");
        String[] before = g.feature().tags();
        copy.param().set("p2s_width", "120[mm]");
        g.feature("r1").set("size", new String[]{"p2s_width", "60[mm]"});
        g.run();
        if (!Arrays.equals(before, g.feature().tags()))
            throw new IllegalStateException("geometry node set changed");
        verifyFixture(copy, "120[mm]", "60[mm]");
    }

    // The host supplies a fresh private staging directory under its admitted
    // output root. Do not publish staging bytes before the host verifies them.
    public static java.nio.file.Path checkpointFixture(Model m, java.nio.file.Path staging,
                                                        boolean revised) throws java.io.IOException {
        String width = revised ? "120[mm]" : "100[mm]";
        String height = revised ? "60[mm]" : "50[mm]";
        verifyFixture(m, width, height);
        java.nio.file.Path dir = java.nio.file.Files.createTempDirectory(staging, "editable-");
        java.nio.file.Path file = dir.resolve("model.mph").toAbsolutePath();
        m.save(file.toString());
        String tag = ModelUtil.uniquetag("editCheck");
        Model reopened = ModelUtil.loadCopy(tag, file.toString());
        try {
            verifyFixture(reopened, width, height);
        } finally {
            ModelUtil.remove(tag);
        }
        return file;
    }
}
