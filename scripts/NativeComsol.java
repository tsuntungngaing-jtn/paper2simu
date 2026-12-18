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

    private static void run(Path out) throws Exception {
        String key = input.readLine();
        if (key == null || !key.matches("[a-f0-9]{32}")) throw new IOException("private session required");
        expect("PREPARE " + key);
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
            event("HELD " + key);
            expect("SOLVE " + key);
            m.sol(seq).runAll();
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
