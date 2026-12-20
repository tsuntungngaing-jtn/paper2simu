import com.comsol.model.Model;
import com.comsol.model.util.ModelUtil;
import java.io.*;
import java.nio.file.*;
import java.util.TreeMap;

/** Only load the saved copy and extract the reviewed quantities. No study run. */
public final class IndependentRead {
    public static void main(String[] args) {
        try {
            if (args.length != 0 || !"READ".equals(new BufferedReader(
                    new InputStreamReader(System.in)).readLine())) throw new IOException("held");
            ModelUtil.initStandalone(false);
            String tag = ModelUtil.uniquetag("verify");
            Model m = ModelUtil.loadCopy(tag, Path.of("model.mph").toRealPath().toString());
            if (m.sol(NativeComsol.solver(m)).isEmpty()) throw new IOException("empty solution");
            NativeRecipe.verifyTree(m);
            StringBuilder text = new StringBuilder().append(ProcessHandle.current().pid()).append('\n');
            for (var entry : new TreeMap<String,Double>(NativeRecipe.extract(m)).entrySet()) {
                if (!Double.isFinite(entry.getValue())) throw new IOException("non-finite");
                text.append(entry.getKey()).append('\t').append(entry.getValue()).append('\n');
            }
            ModelUtil.remove(tag);
            Files.writeString(Path.of("independent.tsv"),text,StandardOpenOption.CREATE_NEW);
        } catch (Throwable e) {
            e.printStackTrace();
            System.exit(1);
        }
        System.exit(0);
    }
}
