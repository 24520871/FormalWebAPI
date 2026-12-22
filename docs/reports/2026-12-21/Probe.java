// Reproduce the AST survey in java-to-lean.md. Requires a JDK, no project dependencies.
import com.sun.source.tree.MethodInvocationTree;
import com.sun.source.tree.MethodTree;
import com.sun.source.util.JavacTask;
import com.sun.source.util.TreePath;
import com.sun.source.util.TreePathScanner;
import com.sun.source.util.Trees;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import javax.lang.model.element.ExecutableElement;
import javax.tools.Diagnostic;
import javax.tools.DiagnosticCollector;
import javax.tools.JavaFileObject;
import javax.tools.ToolProvider;

public class Probe {
    public static void main(String[] args) throws Exception {
        var source = Path.of(args[0]).toAbsolutePath().normalize();
        var compiler = ToolProvider.getSystemJavaCompiler();
        var diagnostics = new DiagnosticCollector<JavaFileObject>();
        var targets = new BufferedReader(new InputStreamReader(System.in)).lines().toList();
        var pending = new HashSet<>(targets);
        if (pending.size() != targets.size() || pending.isEmpty())
            throw new IllegalArgumentException("Expected distinct, nonempty handler keys");
        try (var fm = compiler.getStandardFileManager(diagnostics, Locale.ROOT, null);
             var paths = Files.walk(source)) {
            var files = paths.filter(p -> p.toString().endsWith(".java")).sorted().toList();
            var task = (JavacTask) compiler.getTask(null, fm, diagnostics,
                List.of("-proc:none", "-classpath", args[1], "-Xmaxerrs", "9999"),
                null, fm.getJavaFileObjectsFromPaths(files));
            var trees = Trees.instance(task);
            var calls = new HashMap<String, List<TreePath>>();
            for (var unit : task.parse()) {
                var file = source.relativize(Path.of(unit.getSourceFile().toUri()))
                                 .toString().replace('\\', '/');
                new TreePathScanner<Void, Void>() {
                    @Override @SuppressWarnings("removal")
                    public Void visitMethod(MethodTree method, Void v) {
                        long pos = trees.getSourcePositions().getStartPosition(unit, method);
                        String key = file + ":" + unit.getLineMap().getLineNumber(pos)
                                   + ":" + method.getName();
                        if (!pending.remove(key)) return null;
                        var body = new TreePath(getCurrentPath(), method.getBody());
                        var matches = new ArrayList<TreePath>();
                        calls.put(key, matches);
                        new TreePathScanner<Void, Void>() {
                            @Override public Void visitMethodInvocation(MethodInvocationTree call, Void v) {
                                matches.add(getCurrentPath());
                                return super.visitMethodInvocation(call, v);
                            }
                        }.scan(body, null);
                        return null;
                    }
                }.scan(unit, null);
            }
            if (!pending.isEmpty()) throw new IllegalStateException("Unmatched handlers " + pending);
            long parseErrors = diagnostics.getDiagnostics().stream()
                .filter(d -> d.getKind() == Diagnostic.Kind.ERROR).count();
            // Record paths before analyze() rewrites the trees, then inspect attributed symbols.
            task.analyze();
            int total = 0, unresolved = 0, affected = 0;
            for (var key : targets) {
                var pathsInBody = calls.get(key);
                var missing = pathsInBody.stream()
                    .filter(p -> !(trees.getElement(p) instanceof ExecutableElement))
                    .map(p -> ((MethodInvocationTree) p.getLeaf()).getMethodSelect().toString())
                    .toList();
                total += pathsInBody.size();
                unresolved += missing.size();
                if (!missing.isEmpty()) {
                    affected++;
                    System.out.println(key + " " + missing);
                }
            }
            System.out.printf("%s files=%d parseErrors=%d handlers=%d calls=%d unresolved=%d affected=%d%n",
                source.getParent().getFileName(), files.size(), parseErrors, targets.size(),
                total, unresolved, affected);
        }
    }
}
