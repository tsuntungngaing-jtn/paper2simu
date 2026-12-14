import com.comsol.model.Model;
import com.comsol.model.util.ModelUtil;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.Map;

/** Reviewed, replaceable model definition. No process, solver, or host control. */
public final class NativeRecipe {
    static final String STUDY = "std1";

    static void build(Model m) {
        EditableMph.buildFixture(m);
        m.param().set("p2s_k","10[W/(m*K)]");
        m.param().set("p2s_hot","310[K]");
        m.param().set("p2s_cold","290[K]");
        var c = m.component("comp1");
        c.material().create("mat1","Common");
        var material = c.material("mat1");
        material.label("Isotropic conductor");
        material.selection().all();
        var props = material.propertyGroup("def");
        props.set("thermalconductivity", new String[]{"p2s_k","0","0","0","p2s_k","0","0","0","p2s_k"});
        props.set("density","1000[kg/m^3]");
        props.set("heatcapacity","1000[J/(kg*K)]");
        c.physics().create("ht","HeatTransfer","geom1");
        var ht = c.physics("ht");
        // Only for the single, unpartitioned 2D rectangle in this recipe.
        ht.create("hot","TemperatureBoundary",1);
        ht.feature("hot").selection().set(new int[]{1});
        ht.feature("hot").set("T0","p2s_hot");
        ht.create("cold","TemperatureBoundary",1);
        ht.feature("cold").selection().set(new int[]{4});
        ht.feature("cold").set("T0","p2s_cold");
        c.mesh().create("mesh1");
        var mesh = c.mesh("mesh1");
        mesh.create("tri","FreeTri");
        mesh.run();
        m.study().create(STUDY);
        m.study(STUDY).create("stat","Stationary");
    }

    static void verifyTree(Model m) {
        EditableMph.verifyFixture(m,"100[mm]","50[mm]");
        var c = m.component("comp1");
        var ht = c.physics("ht");
        if (!"310[K]".equals(m.param().get("p2s_hot"))
                || !"290[K]".equals(m.param().get("p2s_cold"))
                || !"10[W/(m*K)]".equals(m.param().get("p2s_k"))
                || !Arrays.asList(c.material().tags()).contains("mat1")
                || !Arrays.asList(c.mesh("mesh1").feature().tags()).contains("tri")
                || !Arrays.asList(m.study(STUDY).feature().tags()).contains("stat")
                || !Arrays.equals(ht.feature("hot").selection().entities(),new int[]{1})
                || !Arrays.equals(ht.feature("cold").selection().entities(),new int[]{4})
                || !"p2s_hot".equals(ht.feature("hot").getString("T0"))
                || !"p2s_cold".equals(ht.feature("cold").getString("T0")))
            throw new IllegalStateException("model tree or boundary changed");
    }

    static void results(Model m) {
        var result = m.result();
        result.dataset().create("p2sdata","Solution");
        result.dataset("p2sdata").set("solution",NativeComsol.solver(m));
        result.create("pgTemp","PlotGroup2D");
        addPlot("pgTemp",m);
        result.numerical().create("meanT","AvSurface");
        var avg = result.numerical("meanT");
        avg.set("data","p2sdata");
        avg.selection().all();
        avg.set("expr",new String[]{"T"});
        avg.set("unit",new String[]{"K"});
    }

    private static void addPlot(String tag, Model m) {
        var plot = m.result(tag);
        plot.label("Temperature (K)");
        plot.set("data","p2sdata");
        plot.create("surface","Surface");
        plot.feature("surface").set("expr","T");
        plot.feature("surface").set("unit","K");
    }

    static Map<String,Double> extract(Model m) {
        var avg = m.result().numerical("meanT");
        if (!"p2sdata".equals(avg.getString("data"))
                || !NativeComsol.solver(m).equals(m.result().dataset("p2sdata").getString("solution"))
                || !Arrays.equals(avg.getStringArray("expr"), new String[]{"T"})
                || !Arrays.equals(avg.getStringArray("unit"), new String[]{"K"}))
            throw new IllegalStateException("quantity, units or dataset mismatch");
        double[][] values = avg.getReal();
        if (values.length != 1 || values[0].length != 1) throw new IllegalStateException("expected one value");
        return Map.of("mean_temperature_K",values[0][0]);
    }

    static Path checkEdit(Model copy, Path out) throws Exception {
        EditableMph.reviseFixture(copy);
        var c = copy.component("comp1");
        c.material("mat1").propertyGroup("def").set("density","1100[kg/m^3]");
        c.physics("ht").feature("hot").set("T0","315[K]");
        c.mesh("mesh1").feature("tri").label("Edited mesh");
        copy.study(STUDY).feature("stat").label("Edited stationary study");
        copy.result("pgTemp").label("Edited plot");
        Path changed = EditableMph.checkpointFixture(copy,out,true);
        String tag = ModelUtil.uniquetag("edited");
        Model saved = ModelUtil.loadCopy(tag,changed.toString());
        try {
            var sc = saved.component("comp1");
            if (!"1100[kg/m^3]".equals(sc.material("mat1").propertyGroup("def").getString("density"))
                    || !"315[K]".equals(sc.physics("ht").feature("hot").getString("T0"))
                    || !"Edited mesh".equals(sc.mesh("mesh1").feature("tri").label())
                    || !"Edited stationary study".equals(saved.study(STUDY).feature("stat").label())
                    || !"Edited plot".equals(saved.result("pgTemp").label()))
                throw new IllegalStateException("reopened edits differ");
        } finally {
            ModelUtil.remove(tag);
        }
        return changed;
    }
}
