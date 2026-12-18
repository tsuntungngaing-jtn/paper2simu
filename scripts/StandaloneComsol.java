import com.comsol.model.Model;
import com.comsol.model.util.ModelUtil;
import java.io.*;
import java.nio.file.*;
import java.util.*;

/** Fixed heat fixture. Each phase owns a separate JVM and a fresh model tag. */
public final class StandaloneComsol {
    static void record(String event) throws IOException {
        Files.writeString(Path.of("events.log"), java.time.Instant.now()+" "+event+"\n",
                          StandardOpenOption.CREATE, StandardOpenOption.APPEND);
    }

    static void quantities(Model m) {
        NativeRecipe.results(m);
        for (String name : List.of("MinSurface", "MaxSurface", "AvSurface")) {
            var n = m.result().numerical().create("check"+name, name);
            n.set("data","p2sdata");
            n.selection().all();
            boolean flux = name.equals("AvSurface");
            n.set("expr",new String[]{flux ? "ht.tfluxx" : "T"});
            n.set("unit",new String[]{flux ? "W/m^2" : "K"});
        }
        var center = m.result().numerical().create("center","Interp");
        center.set("data","p2sdata");
        center.set("expr",new String[]{"T"});
        center.set("unit",new String[]{"K"});
    }

    static void read(Model m, boolean edited, String name) throws Exception {
        if (m.sol(NativeComsol.solver(m)).isEmpty()) throw new IOException("empty solution");
        if (edited) {
            EditableMph.verifyFixture(m,"120[mm]","60[mm]");
            var c = m.component("comp1");
            if (!"15[W/(m*K)]".equals(m.param().get("p2s_k"))
                || !"320[K]".equals(m.param().get("p2s_hot"))
                || !"1100[kg/m^3]".equals(c.material("mat1").propertyGroup("def").getString("density"))
                || !"p2s_hot+10[K]".equals(c.physics("ht").feature("hot").getString("T0"))
                || c.mesh("mesh1").feature("tri").feature("sz").getInt("hauto") != 2)
                throw new IOException("edited tree mismatch");
        } else NativeRecipe.verifyTree(m);
        var center = m.result().numerical("center");
        center.setInterpolationCoordinates(new double[][]{{edited ? 60 : 50},{edited ? 30 : 25}});
        var data = new LinkedHashMap<String,Double>();
        data.put("mean_K",NativeRecipe.extract(m).get("mean_temperature_K"));
        data.put("center_K",center.getData()[0][0][0]);
        data.put("min_K",m.result().numerical("checkMinSurface").getReal()[0][0]);
        data.put("max_K",m.result().numerical("checkMaxSurface").getReal()[0][0]);
        data.put("flux_W_m2",m.result().numerical("checkAvSurface").getReal()[0][0]);
        StringBuilder text = new StringBuilder();
        data.forEach((k,v) -> text.append(k).append(",").append(v).append("\n"));
        Files.writeString(Path.of(name+".csv"),text,StandardOpenOption.CREATE_NEW);
        double[] target = edited ? new double[]{310,310,290,330,5000} : new double[]{300,300,290,310,2000};
        int i=0;
        for (double v : data.values()) {
            double expected = target[i++];
            if (!Double.isFinite(v) || Math.abs(v-expected) > (i==5 ? expected*.01 : .1))
                throw new IOException("heat reference mismatch in "+name);
        }
        record(name+" READBACK_OK");
    }

    static void phase(String action) throws Exception {
        boolean first = action.equals("build"), verify = action.equals("verify");
        if (!first && !verify && !action.equals("edit")) throw new IOException("invalid phase");
        Path original = Path.of("Original.mph").toAbsolutePath();
        Path changed = Path.of("Modified.mph").toAbsolutePath();
        ModelUtil.initStandalone(false);
        record(action+" SESSION "+ModelUtil.getComsolVersion());
        ModelUtil.showProgress(Path.of(action+".progress").toAbsolutePath().toString());
        String tag = ModelUtil.uniquetag("heat");
        Model m = first ? ModelUtil.create(tag) :
            ModelUtil.loadCopy(tag,(verify ? changed : original).toString());
        try {
            if (verify) { read(m,true,"T05"); return; }
            if (first) {
                NativeRecipe.build(m);
                m.component("comp1").mesh("mesh1").feature("tri").create("sz","Size");
            } else {
                read(m,false,"T02");
                m.sol(NativeComsol.solver(m)).clearSolutionData();
                EditableMph.reviseFixture(m);
                m.param().set("p2s_k","15[W/(m*K)]");
                m.param().set("p2s_hot","320[K]");
                var c = m.component("comp1");
                c.material("mat1").propertyGroup("def").set("density","1100[kg/m^3]");
                c.physics("ht").feature("hot").set("T0","p2s_hot+10[K]");
            }
            var mesh = m.component("comp1").mesh("mesh1");
            mesh.feature("tri").feature("sz").set("hauto",first ? 4 : 2);
            mesh.run();
            record(action+" MESH_BUILT");
            if (first) m.study("std1").createAutoSequences("sol");
            var sol = m.sol(NativeComsol.solver(m));
            if (!sol.isEmpty()) throw new IOException("prior data");
            record(action+" SOLVE_CALL");
            sol.runAll();
            record(action+" SOLVE_RETURN");
            Path checkpoint = (first ? original : changed).resolveSibling(action+"-before-results.mph");
            if (Files.exists(checkpoint)) throw new IOException("refusing overwrite");
            m.save(checkpoint.toString());
            if (Files.size(checkpoint) == 0) throw new IOException("empty checkpoint");
            if (first) quantities(m);
            read(m,!first,first ? "T01" : "T04");
            Path output = first ? original : changed;
            if (Files.exists(output)) throw new IOException("refusing overwrite");
            m.save(output.toString());
        } finally { ModelUtil.remove(tag); }
    }

    public static void main(String[] args) {
        try {
            if (args.length != 1 || !"START".equals(new BufferedReader(
                    new InputStreamReader(System.in)).readLine())) throw new IOException("held");
            phase(args[0]);
        } catch (Throwable failure) {
            failure.printStackTrace();
            System.exit(1);
        }
        System.exit(0);
    }
}
