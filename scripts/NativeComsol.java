import com.comsol.model.Model;
import com.comsol.model.util.ModelUtil;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

/** One dedicated JVM per admitted job. Only the host can release the held study. */
public final class NativeComsol {
    interface CheckpointObserver {
        void inspect(Model copy,int index,Path out) throws Exception;
    }
    static CheckpointObserver observer;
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
        // The reader also runs in a fresh JVM, so derive the latest stage from
        // the saved study tree instead of volatile worker state.
        var tags=Arrays.asList(model.study().tags());
        String target=NativeRecipe.STUDY;
        for(int i=2;tags.contains("p2sPhase"+i);i++) target="p2sPhase"+i;
        return solver(model,target);
    }

    static String solver(Model model,String study) {
        String[] tags = model.study(study).getSolverSequences("SolverSequence");
        if (tags.length == 1) {
            var seq = model.sol(tags[0]);
            if (seq.isAttached() && study.equals(seq.study())) return tags[0];
            throw new IllegalStateException("solver not attached to requested study");
        }
        // 6.3 R3 may expose the attached sequence only through All.
        if (tags.length == 0) {
            String selected = null;
            for (String tag : model.study(study).getSolverSequences("All")) {
                var seq = model.sol(tag);
                if (!seq.isAttached() || !study.equals(seq.study())) continue;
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

    // A new study uses only the last field of a separately verified source.
    private static final class Phase {
        final String file, study;
        final double collapse, retry;
        final int iterations;
        final Map<String,Double> fields=new TreeMap<>();
        final double[] grid,full,cuts;
        final String times;
        int part=1;
        String studyTag(int n) { return n==1 ? NativeRecipe.STUDY : "p2sPhase"+n; }
        double end(int n) { return n<=cuts.length ? cuts[n-1] : full[full.length-1]; }
        double[] window(int n) {
            double start=n==1 ? full[0] : end(n-1);
            return Arrays.stream(full).filter(x->x>=start && x<=end(n)).toArray();
        }
        String list(int n) {
            StringJoiner values=new StringJoiner(" ");
            for(double t:window(n)) values.add(Double.toString(t));
            return values.toString();
        }
        String source;
        Phase() throws IOException {
            file=input.readLine();
            study=input.readLine();
            String breaks=input.readLine();
            cuts=breaks.isEmpty()?new double[0]:Arrays.stream(breaks.split(" ")).mapToDouble(Double::parseDouble).toArray();
            String[] args=input.readLine().split(" ");
            collapse=Transient.positive(args[0]);
            retry=Transient.positive(args[1]);
            iterations=Integer.parseInt(args[2]);
            for(String field:input.readLine().split(" ")) {
                String[] pair=field.split("=");
                fields.put(pair[0],Transient.positive(pair[1]));
            }
            full=Arrays.stream(input.readLine().split(" ")).mapToDouble(Double::parseDouble).toArray();
            times=list(1);
            grid=window(1);
        }
        void checkSource(Model m) throws IOException {
            if (study.equals(NativeRecipe.STUDY)) throw new IOException("same study");
            source=solver(m,study);
            var s=m.sol(source);
            double[] t=s.getPVals();
            if (s.isEmpty() || !Arrays.equals(s.getPNames(),new String[]{"t"}) ||
                    t.length==0 || t[t.length-1]!=grid[0]) throw new IOException("wrong source time");
        }
        void bind(Model m) throws IOException {
            var studyNode=m.study(studyTag(part));
            if (studyNode.feature().tags().length!=1) throw new IOException("phase study");
            var step=studyNode.feature(studyNode.feature().tags()[0]);
            step.set("tlist",list(part));
            step.set("useinitsol","on");
            step.set("initmethod","sol");
            String from=part==1 ? study : studyTag(part-1);
            step.set("initstudy",from);
            step.set("solnum","last");
            if (!from.equals(step.getString("initstudy")) || !"last".equals(step.getString("solnum"))
                    || !"sol".equals(step.getString("initmethod"))) throw new IOException("phase binding");
        }
        void controls(Model m,String seq,String feature) throws IOException {
            var time=m.sol(seq).feature(feature);
            time.set("tlist",list(part));
            int groups=0;
            for (String f:time.feature().tags()) {
                var child=time.feature(f);
                if ("Segregated".equals(child.getType())) {
                    if (iterations>0) child.set("maxsegiter",iterations);
                    groups++;
                }
            }
            if (groups>1 || (iterations>0 && groups!=1)) throw new IOException("ambiguous segregated BDF");
            System.err.println("Phase from "+(part==1?study:studyTag(part-1))+" last t="+window(part)[0]+" to "+seq);
        }
        String next(Model m,Transient tx) throws Exception {
            String tag=studyTag(++part);
            m.study().create(tag);
            m.study(tag).create("time","Transient");
            bind(m);
            m.study(tag).createAutoSequences("sol");
            String seq=solver(m,tag);
            if(!m.sol(seq).isEmpty()) throw new IOException("nonempty stage");
            tx.feature=null;
            tx.configure(m,seq);
            controls(m,seq,tx.feature);
            return seq;
        }
        // Algebraic variables can be projected by DAE initialization. Compare only
        // declared differential fields, in the same mesh and DOF layout.
        void continuity(Model m) throws IOException {
            var before=m.sol(part==1 ? source : solver(m,studyTag(part-1)));
            var after=m.sol(solver(m,studyTag(part)));
            var a=before.xmeshInfo().dofs();
            var b=after.xmeshInfo().dofs();
            int[] ia=a.nameInds(), ib=b.nameInds(), sa=a.solVectorInds(), sb=b.solVectorInds();
            int[] na=a.nodes(), nb=b.nodes();
            String[] names=a.dofNames(), other=b.dofNames();
            if(ia.length!=ib.length || !Arrays.equals(na,nb))
                throw new IOException("unmatched DOF layout");
            double[] left=before.getU(before.getPVals().length), right=after.getU(1);
            for(var field:fields.entrySet()) {
                int count=0;
                double maximum=0;
                for(int i=0;i<ia.length;i++) {
                    if(!field.getKey().equals(names[ia[i]])) continue;
                    if(!field.getKey().equals(other[ib[i]]) || sa[i]<0 || sb[i]<0)
                        throw new IOException("unmatched field "+field.getKey());
                    maximum=Math.max(maximum,Math.abs(left[sa[i]]-right[sb[i]]));
                    count++;
                }
                System.err.println("continuity "+field.getKey()+" count="+count+" maxAbs="+maximum);
                if(count==0 || !(maximum<=field.getValue()))
                    throw new IOException("discontinuous field "+field.getKey());
            }
        }
        void verify(double[] t) throws IOException {
            double[] grid=window(part);
            if (t.length!=grid.length) throw new IOException("missing phase outputs");
            for(int i=0;i<t.length;i++)
                if (!(Math.abs(t[i]-grid[i])<1e-8)) throw new IOException("phase time mismatch");
        }
    }

    /** Native condition evaluated at accepted steps even while runAll is blocking. */
    private static final class StepTrial {
        final double collapse,retry;
        StepTrial(double collapse,double retry) {
            this.collapse=collapse;
            this.retry=retry;
        }
        void install(Model m,String seq,String feature,double start) {
            var time=m.sol(seq).feature(feature);
            if(!Arrays.asList(time.feature().tags()).contains("p2sStop"))
                time.create("p2sStop","StopCondition");
            var stop=time.feature("p2sStop");
            stop.setIndex("stopcondarr","if(t>"+start+"[s],timestep/1[s]-"+collapse+",1)",0);
            stop.setIndex("stopcondterminateon","negative",0);
            stop.setIndex("stopconddesc","Accepted BDF step below the declared numerical floor",0);
            stop.setIndex("stopcondActive","on",0);
            for (String prop:new String[]{"stopcondarr","stopcondterminateon","stopconddesc","stopcondActive"})
                if(stop.getStringArray(prop).length!=1) throw new IllegalStateException("stop condition "+prop);
        }
        void run(Model m,String seq,String feature,Path out,Phase phase,int part,double end) throws Exception {
            var sol=m.sol(seq);
            Path progress=out.resolve("progress.log");
            long offset=Files.exists(progress)?Files.size(progress):0;
            sol.runAll();
            double[] t=sol.getPVals();
            if (t.length>0 && Math.abs(t[t.length-1]-end)<1e-9) return;
            // A partial return alone never implies a numerical collapse.
            boolean stopped=false;
            try (var reader=new RandomAccessFile(progress.toFile(),"r")) {
                reader.seek(offset);
                String line;
                while ((line=reader.readLine())!=null)
                    if (line.contains("(Accepted BDF step below the declared numerical floor)"))
                        stopped=true;
            }
            if (!stopped) throw new IOException("unconfirmed phase interruption");
            if (phase!=null) phase.checkSource(m);
            Files.writeString(out.resolve("correction-"+part+".log"),"RETRY_FROM_SOURCE below_s="+collapse+
                " initial="+retry+" order=1\n",StandardOpenOption.CREATE_NEW);
            sol.clearSolutionData();
            var time=sol.feature(feature);
            int requestedOrder=time.getInt("maxorder");
            String initialActive=time.getString("initialstepbdfactive");
            String initialValue=time.getString("initialstepbdf");
            time.set("maxorder",1);
            time.set("initialstepbdfactive","on");
            time.set("initialstepbdf",retry);
            if(time.getInt("maxorder")!=1 || time.getDouble("initialstepbdf")!=retry)
                throw new IOException("unconfirmed correction");
            sol.runAll();
            double[] complete=sol.getPVals();
            if (complete.length==0 || complete[complete.length-1]!=end)
                throw new IOException("second collapse; keep verified source");
            if (phase==null) {
                time.set("maxorder",requestedOrder);
                time.set("initialstepbdf",initialValue);
                time.set("initialstepbdfactive",initialActive);
            }
            Files.writeString(out.resolve("correction-"+part+".log"),"REACHED_TARGET\n",StandardOpenOption.APPEND);
        }
    }

    // A single time-only BDF sequence in seconds.
    private static final class Transient {
        Phase phase;
        StepTrial trial;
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
            var study=m.study(phase==null ? NativeRecipe.STUDY : phase.studyTag(phase.part));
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
            if (phase!=null) {
                phase.checkSource(m);
                if (phase.end(phase.part)!=end) throw new IOException("wrong phase endpoint");
                phase.verify(m.sol(solver(m,phase.studyTag(phase.part))).getPVals());
                return;
            }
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
            double previous=phase==null ? 0 : phase.grid[0];
            int index=0;
            while (previous<target) {
                String[] line=input.readLine().split(" ");
                if (line.length!=4 || !line[0].equals("ADVANCE") || !line[1].equals(key))
                    throw new IOException("missing scoped advance");
                double end=positive(line[2]);
                if (!(previous<end && end<=target)) throw new IOException("invalid segment");
                if (phase!=null && index>0) seq=phase.next(m,this);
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
                int oldCount=phase!=null || previous==0 ? 0 : sol.getPVals().length;
                double[] boundary=oldCount==0 ? null : sol.getU(oldCount);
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
                if (phase==null) sol.feature(feature).set("tlist","range("+previous+","+output+","+end+")");
                if (trial!=null) {
                    trial.install(m,seq,feature,previous);
                    trial.run(m,seq,feature,out,phase,index+1,end);
                }
                else sol.runAll();
                if (phase==null && previous>0) {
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
                    if (phase!=null) phase.continuity(check);
                    if (observer!=null) observer.inspect(check,index,out);
                    int last=sol.getPVals().length;
                    double[] u=sol.getU(last);
                    if (u.length==0 || !Arrays.equals(u,check.sol(phase==null ? solver(check) : solver(check,phase.studyTag(phase.part))).getU(last)))
                        throw new IOException("changed saved state");
                    for (double x:u) if (!Double.isFinite(x)) throw new IOException("nonfinite field");
                } catch (Exception failure) {
                    ModelUtil.remove(copy);
                    throw failure;
                }
                if ((restore || phase!=null) && end<target) {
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
        else if (("PREPARE_PHASE "+key).equals(prepare)) {
            tx=new Transient(input.readLine());
            tx.phase=new Phase();
            tx.trial=new StepTrial(tx.phase.collapse,tx.phase.retry);
        }
        else if (("PREPARE_ADAPT "+key).equals(prepare)) {
            tx=new Transient(input.readLine());
            String[] args=input.readLine().split(" ");
            tx.trial=new StepTrial(Transient.positive(args[0]),Transient.positive(args[1]));
        }
        else if (!("PREPARE "+key).equals(prepare)) throw new IOException("missing prepare");
        ModelUtil.initStandalone(false);
        ModelUtil.showProgress(out.resolve("progress.log").toString());
        String tag = ModelUtil.uniquetag("p2s");
        Phase phase=tx==null ? null : tx.phase;
        Model m = phase==null ? ModelUtil.create(tag) : ModelUtil.loadCopy(tag,phase.file);
        try {
            if (phase!=null) {
                phase.checkSource(m);
                if (Arrays.asList(m.study().tags()).contains(NativeRecipe.STUDY))
                    throw new IOException("destination study exists");
                for(String tag0:m.study().tags()) if(tag0.matches("p2sPhase[0-9]+"))
                    throw new IOException("reserved stage tag already exists");
            }
            NativeRecipe.build(m);
            if (phase!=null) phase.bind(m);
            NativeRecipe.verifyTree(m);
            m.study(NativeRecipe.STUDY).createAutoSequences("sol");
            String seq = solver(m);
            if (!m.sol(seq).isEmpty()) throw new IllegalStateException("unexpected prior result");
            if (tx!=null) tx.configure(m,seq);
            if (phase!=null) phase.controls(m,seq,tx.feature);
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
