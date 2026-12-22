// Read-only javac frontend. Run with "java Frontend.java <source-root> [classpath]".
// Retain unsupported nodes so lowering cannot accidentally skip a statement.
import com.sun.source.tree.*;
import com.sun.source.util.*;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.stream.Collectors;
import javax.lang.model.element.ExecutableElement;
import javax.tools.*;

public final class Frontend {
    private final CompilationUnitTree unit;
    private final Trees trees;
    private final String file;
    private final Map<Tree, Map<String, Object>> calls = new IdentityHashMap<>();
    private final Map<BinaryTree, Map<String, Object>> equality = new IdentityHashMap<>();
    private final Map<Tree, TreePath> paths = new IdentityHashMap<>();

    private Frontend(Path root, CompilationUnitTree unit, Trees trees) {
        this.unit = unit;
        this.trees = trees;
        this.file = root.relativize(Path.of(unit.getSourceFile().toUri())).toString().replace('\\', '/');
    }

    private static String quote(String s) {
        var out = new StringBuilder("\"");
        for (char c : s.toCharArray()) {
            if (c == '"' || c == '\\') out.append('\\').append(c);
            else if (c < 32 || Character.isSurrogate(c)) out.append(String.format("\\u%04x", (int)c));
            else out.append(c);
        }
        return out.append('"').toString();
    }

    private static String json(Object o) {
        if (o == null || o instanceof Number) return String.valueOf(o);
        if (o instanceof List<?> l)
            return l.stream().map(Frontend::json).collect(Collectors.joining(",", "[", "]"));
        if (o instanceof Map<?, ?> m)
            return m.entrySet().stream().sorted(Comparator.comparing(e -> e.getKey().toString()))
                .map(e -> quote(e.getKey().toString()) + ":" + json(e.getValue()))
                .collect(Collectors.joining(",", "{", "}"));
        return quote(o.toString());
    }

    @SuppressWarnings("removal")
    private Map<String, Object> node(Tree t) {
        var n = new LinkedHashMap<String, Object>();
        n.put("kind", t.getKind().name());
        n.put("file", file);
        long pos = trees.getSourcePositions().getStartPosition(unit, t);
        n.put("line", unit.getLineMap().getLineNumber(pos));
        return n;
    }

    private void modifiers(Map<String, Object> n, ModifiersTree mods) {
        n.put("annotations", mods.getAnnotations().stream().map(Object::toString).toList());
        var annotations = new TreeMap<String, Object>();
        for (var a : mods.getAnnotations()) {
            var args = new TreeMap<String, Object>();
            for (var arg : a.getArguments()) {
                String key = "value";
                if (arg instanceof AssignmentTree assignment) {
                    key = assignment.getVariable().toString();
                    arg = assignment.getExpression();
                }
                args.put(key, arg instanceof LiteralTree lit ? lit.getValue() : arg.toString());
            }
            String name = a.getAnnotationType().toString();
            annotations.put(name.substring(name.lastIndexOf('.') + 1), args);
        }
        n.put("attributes", annotations);
        n.put("flags", mods.getFlags().stream().map(Object::toString).sorted().toList());
    }

    private Object tree(Tree t) {
        if (t == null) return null;
        if (t instanceof ParenthesizedTree p) return tree(p.getExpression());
        var n = node(t);
        if (t instanceof ClassTree c) {
            n.put("package", String.valueOf(unit.getPackageName()));
            n.put("name", c.getSimpleName().toString());
            n.put("implements", c.getImplementsClause().stream().map(Object::toString).toList());
            n.put("extends", Objects.toString(c.getExtendsClause(), ""));
            modifiers(n, c.getModifiers());
            n.put("members", c.getMembers().stream().map(this::tree).toList());
        } else if (t instanceof MethodTree m) {
            modifiers(n, m.getModifiers());
            n.put("name", m.getName().toString());
            n.put("type", Objects.toString(m.getReturnType(), ""));
            n.put("params", m.getParameters().stream().map(this::tree).toList());
            if (m.getBody() != null)
                n.put("body", m.getBody().getStatements().stream().map(this::tree).toList());
        } else if (t instanceof VariableTree v) {
            modifiers(n, v.getModifiers());
            n.put("name", v.getName().toString());
            n.put("type", Objects.toString(v.getType(), ""));
            n.put("init", tree(v.getInitializer()));
        } else if (t instanceof BlockTree block) {
            n.put("body", block.getStatements().stream().map(this::tree).toList());
        } else if (t instanceof IfTree branch) {
            n.put("test", tree(branch.getCondition()));
            n.put("then", tree(branch.getThenStatement()));
            n.put("else", tree(branch.getElseStatement()));
        } else if (t instanceof ThrowTree exception) {
            n.put("expr", tree(exception.getExpression()));
        } else if (t instanceof NewClassTree ctor && ctor.getClassBody() == null) {
            n.put("text", ctor.toString());
            n.put("type", ctor.getIdentifier().toString());
            n.put("args", ctor.getArguments().stream().map(this::tree).toList());
        } else if (t instanceof BinaryTree b) {
            n.put("left", tree(b.getLeftOperand()));
            n.put("right", tree(b.getRightOperand()));
            if (b.getKind() == Tree.Kind.EQUAL_TO || b.getKind() == Tree.Kind.NOT_EQUAL_TO)
                equality.put(b, n);
        } else if (t instanceof UnaryTree u) {
            n.put("expr", tree(u.getExpression()));
        } else if (t instanceof ConditionalExpressionTree c) {
            n.put("test", tree(c.getCondition()));
            n.put("then", tree(c.getTrueExpression()));
            n.put("else", tree(c.getFalseExpression()));
        } else if (t instanceof LiteralTree lit) {
            n.put("value", lit.getValue());
        } else if (t instanceof AssignmentTree assignment) {
            n.put("target", tree(assignment.getVariable()));
            n.put("expr", tree(assignment.getExpression()));
        } else if (t instanceof ReturnTree r) {
            n.put("expr", tree(r.getExpression()));
        } else if (t instanceof ExpressionStatementTree s) {
            n.put("expr", tree(s.getExpression()));
        } else if (t instanceof MethodInvocationTree call) {
            if (call.getMethodSelect() instanceof MemberSelectTree sel) {
                n.put("receiver", tree(sel.getExpression()));
                n.put("name", sel.getIdentifier().toString());
            } else n.put("name", call.getMethodSelect().toString());
            n.put("args", call.getArguments().stream().map(this::tree).toList());
            calls.put(t, n);
        } else if (t instanceof LambdaExpressionTree l) {
            n.put("params", l.getParameters().stream().map(p -> p.getName().toString()).toList());
            n.put("body", tree(l.getBody()));
        } else if (t instanceof MemberReferenceTree r) {
            n.put("type", r.getQualifierExpression().toString());
            n.put("mode", r.getMode().name());
        } else if (t instanceof IdentifierTree i) {
            n.put("name", i.getName().toString());
        } else n.put("text", t.toString());
        return n;
    }

    private void collectPaths() {
        new TreePathScanner<Void, Void>() {
            @Override public Void visitBinary(BinaryTree t, Void v) {
                if (equality.containsKey(t)) paths.put(t, getCurrentPath());
                return super.visitBinary(t, v);
            }
            @Override public Void visitMethodInvocation(MethodInvocationTree t, Void v) {
                if (calls.containsKey(t)) paths.put(t, getCurrentPath());
                return super.visitMethodInvocation(t, v);
            }
        }.scan(unit, null);
    }

    private int resolve() {
        int missing = 0;
        equality.forEach((expr, node) -> {
            var path = paths.get(expr);
            var left = trees.getTypeMirror(new TreePath(path, expr.getLeftOperand()));
            var right = trees.getTypeMirror(new TreePath(path, expr.getRightOperand()));
            node.put("primitiveEquality", (left != null && left.getKind().isPrimitive())
                    || (right != null && right.getKind().isPrimitive()));
        });
        for (var e : calls.entrySet()) {
            var path = paths.get(e.getKey());
            if (trees.getElement(path) instanceof ExecutableElement method) {
                e.getValue().put("owner", method.getEnclosingElement().toString());
                e.getValue().put("signature", method.toString());
                e.getValue().put("result", String.valueOf(trees.getTypeMirror(path)));
            } else missing++;
        }
        return missing;
    }

    public static void main(String[] args) throws IOException {
        Path root = Path.of(args[0]).toAbsolutePath().normalize();
        var compiler = ToolProvider.getSystemJavaCompiler();
        var diagnostics = new DiagnosticCollector<JavaFileObject>();
        try (var fm = compiler.getStandardFileManager(diagnostics, Locale.ROOT, StandardCharsets.UTF_8);
             var paths = Files.walk(root)) {
            var files = paths.filter(p -> p.toString().endsWith(".java")).sorted().toList();
            if (files.isEmpty()) throw new IllegalArgumentException("No Java files under " + root);
            var task = (JavacTask) compiler.getTask(null, fm, diagnostics,
                List.of("-proc:none", "-classpath", args.length > 1 ? args[1] : root.toString(),
                        "-Xmaxerrs", "9999"), null, fm.getJavaFileObjectsFromPaths(files));
            var trees = Trees.instance(task);
            var readers = new ArrayList<Frontend>();
            var classes = new ArrayList<Object>();
            // Snapshot syntax before analyze adds synthetic members and rewrites nodes.
            for (var unit : task.parse()) {
                var reader = new Frontend(root, unit, trees);
                readers.add(reader);
                for (var t : unit.getTypeDecls())
                    if (t instanceof ClassTree) classes.add(reader.tree(t));
                reader.collectPaths();
            }
            for (var d : diagnostics.getDiagnostics())
                if (d.getKind() == Diagnostic.Kind.ERROR) throw new IOException(d.toString());
            task.analyze();
            int missing = readers.stream().mapToInt(Frontend::resolve).sum();
            var errors = diagnostics.getDiagnostics().stream()
                .filter(d -> d.getKind() == Diagnostic.Kind.ERROR)
                .collect(Collectors.groupingBy(Diagnostic::getCode, Collectors.counting()));
            var metrics = Map.of("jdk", Runtime.version().toString(), "files", files.size(), "analysis_errors", errors,
                "calls", readers.stream().mapToInt(r -> r.calls.size()).sum(),
                "unresolved_calls", missing);
            System.out.println(json(Map.of("classes", classes, "metrics", metrics)));
        }
    }
}
