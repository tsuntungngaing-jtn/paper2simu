import com.comsol.model.Model;
import com.comsol.model.util.ModelUtil;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

/** One dedicated JVM per admitted job. Only the host can release the held study. */
public final class NativeComsol {
    private static final PrintStream control = System.out;
    private static final BufferedReader input =
        new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));

    private static void expect(String expected) throws IOException {
        if (!expected.equals(input.readLine())) throw new IOException("missing or out-of-order release");
    }

    private static void event(String name) {
        control.println("P2S " + name);
        control.flush();
        if (control.checkError()) throw new IllegalStateException("host channel lost");
    }

    static String solver(Model model) {
        String[] tags = model.study(NativeRecipe.STUDY).getSolverSequences("SolverSequence");
        if (tags.length == 1) {
            var seq = model.sol(tags[0]);
            if (seq.isAttached() && NativeRecipe.STUDY.equals(seq.study())) return tags[0];
            throw new IllegalStateException("solver not attached to requested study");
        }
        // 6.3 R3 may expose the attached sequence only through All.
        if (tags.length == 0) {
            String selected = null;
            for (String tag : model.study(NativeRecipe.STUDY).getSolverSequences("All")) {
                var seq = model.sol(tag);
                if (!seq.isAttached() || !NativeRecipe.STUDY.equals(seq.study())) continue;
                if (selected != null) throw new IllegalStateException("ambiguous attached solver");
                selected = tag;
            }
            if (selected != null) return selected;
        }
        throw new IllegalStateException("expected one attached solver");
    }

    private static SortedMap<String,Double> read(Model model) {
        if (model.sol(solver(model)).isEmpty()) throw new IllegalStateException("empty solution");
        NativeRecipe.verifyTree(model);
        SortedMap<String,Double> values = new TreeMap<>(NativeRecipe.extract(model));
        if (values.isEmpty()) throw new IllegalStateException("no numerical results");
        for (var entry : values.entrySet()) {
            if (!entry.getKey().matches("[A-Za-z][A-Za-z0-9_]{0,79}") ||
                !Double.isFinite(entry.getValue())) throw new IllegalStateException("invalid result");
        }
        return values;
    }

    // A single, time-only BDF sequence in seconds. No external checkpoint paths.
    private static final class Transient {
        final String mode;
        final double step, output, target;
        String feature;
        final boolean restore,strict;
        final String consistent;
        final int order;
        final double initial,floor;
        Transient(String line) throws IOException {
            String[] v = line.split(" ");
            if (v.length != 10 || !v[4].matches("live|restore") || !(v[0].equals("manual") || v[0].equals("maximum") || v[0].equals("auto")))
                throw new IOException("invalid transient settings");
            restore=v[4].equals("restore");
            consistent=v[5];
            order=Integer.parseInt(v[6]);
            initial=Double.parseDouble(v[7]);
            strict="1".equals(v[8]);
            floor=v[0].equals("auto") ? 0 : positive(v[9]);
            mode=v[0];
            step=mode.equals("auto") ? 0 : positive(v[1]); output=positive(v[2]); target=positive(v[3]);
        }
        static double positive(String v) throws IOException {
            double value=Double.parseDouble(v);
            if (!(value>0 && Double.isFinite(value))) throw new IOException("invalid time");
            return value;
        }
        void configure(Model m,String seq) throws Exception {
            var study=m.study(NativeRecipe.STUDY);
            String[] stages=study.feature().tags();
            if (stages.length!=1 || !"Transient".equals(study.feature(stages[0]).getType())
                    || !"s".equals(study.feature(stages[0]).getString("tunit")))
                throw new IOException("expected one transient study in seconds");
            for (String f:m.sol(seq).feature().tags()) {
                if (m.sol(seq).feature(f).getType().equals("Time")) {
                    if (feature!=null) throw new IOException("ambiguous time solver");
                    feature=f;
                }
            }
            if (feature==null) throw new IOException("no time solver");
            var time=m.sol(seq).feature(feature);
            if (!"bdf".equals(time.getString("timemethod"))) throw new IOException("expected BDF");
            String prop=null;
            if (mode.equals("manual")) {
                time.set("tstepsbdf","manual");
                prop="timestepbdf";
            } else {
                if ("manual".equals(time.getString("tstepsbdf"))) throw new IOException("manual BDF");
                if (mode.equals("auto")) time.set("maxstepconstraintbdf","auto");
                else {
                    time.set("maxstepconstraintbdf","const");
                    prop="maxstepbdf";
                }
            }
            if (prop!=null) time.set(prop,step);
            if ((prop!=null && Double.compare(time.getDouble(prop),step)!=0) ||
                (mode.equals("manual") ? !"manual".equals(time.getString("tstepsbdf"))
                    : !(mode.equals("auto")?"auto":"const").equals(time.getString("maxstepconstraintbdf"))))
                throw new IOException("internal step readback");
            if (order>0) time.set("maxorder",order);
            if (initial>0) {
                time.set("initialstepbdfactive","on");
                time.set("initialstepbdf",initial);
            }
            if (strict) time.set("tstepsbdf","strict");
            if ((order>0 && time.getInt("maxorder")!=order)
                    || (initial>0 && time.getDouble("initialstepbdf")!=initial)
                    || (strict && !"strict".equals(time.getString("tstepsbdf"))))
                throw new IOException("BDF profile mismatch");
            time.set("tout","tlist");
        }
        void verify(Model m,double end) throws IOException {
            var sol=m.sol(solver(m));
            String[] names=sol.getPNames();
            double[] times=sol.getPVals();
            if (sol.isEmpty() || names.length!=1 || !"t".equals(names[0]) || times.length<2
                || times[0]!=0 || !Double.isFinite(times[times.length-1])
                || Math.abs(times[times.length-1]-end)>1e-9*Math.abs(end))
                throw new IOException("incomplete time window");
            for (int i=1;i<times.length;i++)
                if (!(times[i]>times[i-1]) || Math.abs(times[i]-i*output)>1e-9*Math.abs(end))
                    throw new IOException("lost output history");
        }
        static void boundary(double[] prior,double[] next) throws IOException {
            if (prior.length!=next.length || prior.length==0) throw new IOException("DOF change");
            double ulps=0, delta=0;
            for (int i=0;i<prior.length;i++) {
                double error=Math.abs(prior[i]-next[i]);
                delta=Math.max(delta,error);
                ulps=Math.max(ulps,error/Math.ulp(Math.max(1.0,Math.max(Math.abs(prior[i]),Math.abs(next[i])))));
            }
            System.err.println("restart max_delta="+delta+" max_ulps="+ulps);
            if (!(ulps<=64)) throw new IOException("restart vector differs beyond roundoff");
        }
        Model solve(Model m,String seq,Path out,String key) throws Exception {
            double previous=0;
            int index=0;
            while (previous<target) {
                String[] line=input.readLine().split(" ");
                if (line.length!=4 || !line[0].equals("ADVANCE") || !line[1].equals(key))
                    throw new IOException("missing scoped advance");
                double end=positive(line[2]);
                if (!(previous<end && end<=target)) throw new IOException("invalid segment");
                var sol=m.sol(seq);
                double cap=mode.equals("auto") ? Double.parseDouble(line[3]) : positive(line[3]);
                if (!Double.isFinite(cap) || cap<floor || cap>step || (previous==0 && cap!=step))
                    throw new IOException("outside frozen step envelope");
                if (mode.equals("maximum")) {
                    sol.feature(feature).set("maxstepbdf",cap);
                    if (sol.feature(feature).getDouble("maxstepbdf")!=cap)
                        throw new IOException("wrong numerical correction");
                }
                System.err.println("segment "+previous+" to "+end+" BDF "+mode+" "+cap);
                int oldCount=previous==0 ? 0 : sol.getPVals().length;
                double[] boundary=previous==0 ? null : sol.getU(oldCount);
                String source="p2sprior"+index;
                if (oldCount>0) {
                    sol.copySolution(source);
                    String variables=null;
                    for (String f:sol.feature().tags()) {
                        if (sol.feature(f).getType().equals("Variables")) {
                            if (variables!=null) throw new IOException("multiple dependent variable nodes");
                            variables=f;
                        }
                    }
                    if (variables==null) throw new IOException("missing variables");
                    var vars=sol.feature(variables);
                    vars.set("initmethod","sol");
                    vars.set("initsol",source);
                    vars.set("solnum","last");
                    if (index>1) m.sol().remove("p2sprior"+(index-1));
                    if (!consistent.equals("default"))
                        sol.feature(feature).set("consistent",consistent);
                }
                sol.feature(feature).set("tlist","range("+previous+","+output+","+end+")");
                sol.runAll();
                if (previous>0) {
                    double[] grid=sol.getPVals();
                    if (grid.length==0 || grid[0]!=previous)
                        throw new IOException("restart field or initial time mismatch");
                    boundary(boundary,sol.getU(1));
                    String join="p2sjoin";
                    sol.create(join,"CombineSolution");
                    sol.feature(join).set("soloper","concatenation");
                    sol.feature(join).set("cssol1",source);
                    sol.feature(join).set("cssol2","current");
                    sol.feature(join).set("concatmethod","firstprecedence");
                    sol.runFrom(join);
                    sol.feature().remove(join);
                    double[] merged=sol.getPVals();
                    System.err.println("merged "+Arrays.toString(Arrays.copyOf(merged,Math.min(10,merged.length))));
                    if (merged.length>oldCount && merged[oldCount-1]==previous && merged[oldCount]==previous) {
                        sol.create(join,"CombineSolution");
                        var prune=sol.feature(join);
                        prune.set("soloper","remsol");
                        prune.set("removesol","current");
                        prune.set("solnum","manual");
                        prune.set("manualsolnum",new int[]{oldCount+1});
                        sol.runFrom(join);
                        sol.feature().remove(join);
                    }
                }
                verify(m,end);
                if (oldCount>0 && !Arrays.equals(boundary,sol.getU(oldCount)))
                    throw new IOException("continuation changed the checkpoint state");
                Path file=out.resolve("point-"+(++index)+".mph");
                if (Files.exists(file)) throw new IOException("checkpoint exists");
                m.save(file.toString());
                String copy=ModelUtil.uniquetag("point");
                Model check=ModelUtil.loadCopy(copy,file.toString());
                try {
                    verify(check,end);
                    int last=sol.getPVals().length;
                    double[] u=sol.getU(last);
                    if (u.length==0 || !Arrays.equals(u,check.sol(solver(check)).getU(last)))
                        throw new IOException("changed saved state");
                    for (double x:u) if (!Double.isFinite(x)) throw new IOException("nonfinite field");
                } catch (Exception failure) {
                    ModelUtil.remove(copy);
                    throw failure;
                }
                if (restore && end<target) {
                    ModelUtil.remove(m.tag());
                    m=check;
                    seq=solver(m);
                } else ModelUtil.remove(copy);
                event("POINT "+index+" "+key);
                previous=end;
            }
            return m;
        }
    }

    private static void run(Path out) throws Exception {
        String key = input.readLine();
        if (key == null || !key.matches("[a-f0-9]{32}")) throw new IOException("private session required");
        String prepare=input.readLine();
        Transient tx=null;
        if (("PREPARE_TIME "+key).equals(prepare)) tx=new Transient(input.readLine());
        else if (!("PREPARE "+key).equals(prepare)) throw new IOException("missing prepare");
        ModelUtil.initStandalone(false);
        ModelUtil.showProgress(out.resolve("progress.log").toString());
        String tag = ModelUtil.uniquetag("p2s");
        Model m = ModelUtil.create(tag);
        try {
            NativeRecipe.build(m);
            NativeRecipe.verifyTree(m);
            m.study(NativeRecipe.STUDY).createAutoSequences("sol");
            String seq = solver(m);
            if (!m.sol(seq).isEmpty()) throw new IllegalStateException("unexpected prior result");
            if (tx!=null) tx.configure(m,seq);
            event("HELD " + key);
            expect("SOLVE " + key);
            if (tx==null) m.sol(seq).runAll();
            else {
                m=tx.solve(m,seq,out,key);
                tag=m.tag();
            }
            event("RETURNED " + key);
            expect("SAVE " + key);
            Path checkpoint = out.resolve("solved-before-results.mph");
            if (Files.exists(checkpoint)) throw new IOException("refusing overwrite");
            m.save(checkpoint.toString());
            if (Files.size(checkpoint) == 0) throw new IOException("empty checkpoint");
            NativeRecipe.results(m);
            var first = read(m);
            Path mph = out.resolve("model.mph");
            if (Files.exists(mph)) throw new IOException("refusing overwrite");
            m.save(mph.toString());
            if (Files.size(mph) == 0) throw new IOException("empty MPH");
            ModelUtil.remove(tag);
            tag = null;
            String copy = ModelUtil.uniquetag("readback");
            Model reopened = ModelUtil.loadCopy(copy, mph.toString());
            try {
                if (tx!=null) tx.verify(reopened,tx.target);
                var second = read(reopened);
                if (!first.keySet().equals(second.keySet())) throw new IOException("result keys changed");
                StringBuilder csv = new StringBuilder("quantity,computed,reopened\n");
                for (var e : first.entrySet()) {
                    double a = e.getValue(), b = second.get(e.getKey());
                    if (Math.abs(a-b) > 1e-10*Math.max(1.0, Math.abs(a)))
                        throw new IOException("saved result differs: " + e.getKey());
                    csv.append(e.getKey()).append(',').append(a).append(',').append(b).append('\n');
                }
                Files.writeString(out.resolve("results.csv"),csv,StandardOpenOption.CREATE_NEW);
                // The delivered MPH is never modified by this independent edit check.
                Path edited = NativeRecipe.checkEdit(reopened, out).toRealPath();
                if (!edited.startsWith(out) || Files.isSameFile(mph,edited))
                    throw new IOException("expected distinct private edit check");
                Files.writeString(out.resolve("edit-copy.txt"),out.relativize(edited).toString(),
                                  StandardOpenOption.CREATE_NEW);
            } finally {
                ModelUtil.remove(copy);
            }
            event("REOPENED " + key);
        } finally {
            if (tag != null) ModelUtil.remove(tag);
        }
    }

    public static void main(String[] args) {
        if (args.length == 1 && args[0].equals("check")) {
            System.out.println("COMSOL_NATIVE_LIFECYCLE_LINKED_NO_SESSION");
            return;
        }
        if (args.length == 1 && args[0].equals("connect")) {
            try {
                ModelUtil.initStandalone(false);
                System.out.println("P2S_BUILD " + ModelUtil.getComsolVersion());
            } catch (Throwable error) {
                error.printStackTrace(System.err);
                System.exit(1);
            }
            System.exit(0);
        }
        if (args.length != 1 || !args[0].equals("worker")) throw new IllegalArgumentException("worker required");
        System.setOut(System.err);
        try {
            run(Path.of("").toRealPath());
        } catch (Throwable error) {
            error.printStackTrace(System.err);
            System.exit(1);
        }
        System.exit(0);
    }
}
