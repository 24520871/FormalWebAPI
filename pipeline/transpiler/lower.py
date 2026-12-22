"""Lower attributed Java to a tree of typed lets, option matches, branches and effects.

The continuation-based sequence/statement split adapts leanfran MethodModel.java
to a Spring handler returning State × Response. See third_party/README.md.
"""
from __future__ import annotations

from .bindings import call, element, identifier, members, method, only_expr, unique
from .expressions import Term, Unsupported, canonical, pure, require
from .spring import Spring, bind_param, http_status, json_scalar, route

JAVA = {"Int32": "Integer", "Int64": "Long", "Bool": "Boolean"}


class Lowerer(Spring):
    def lower(self, h):
        ctrl = unique((c for c in self.classes if c["file"] == h["file"]
                       and "@RestController" in c["annotations"]), h, "REST controller")
        m = unique((x for x in members(ctrl, "METHOD") if x["name"] == h["java_method"]
                    and x["line"] == h["lines"][0]), ctrl, "P5 method at source line")
        route(ctrl, m, h)
        return Program(self, ctrl).compile(m, h)


class Program:
    def __init__(self, model, ctrl):
        self.model = model
        self.ctrl = ctrl
        self.count = 0
        self.steps = 0
        self.in_helper = False
        self.dependencies = []
        self.encoders = []

    def fresh(self):
        self.count += 1
        return f"v{self.count}"

    def compile(self, m, h):
        env, prefix = {}, []
        for p in m["params"]:
            typ, source = bind_param(p, h)
            name = self.fresh()
            prefix.append(dict(op="bind", name=name, value=source, missing={"status": 400}, line=p["line"]))
            env[p["name"]] = Term(typ, name)
        body = self.sequence(m.get("body", []), env)
        return dict(parameters=prefix, body=body, dependencies=self.dependencies, encoders=self.encoders)

    def bean(self, cls, expr, args):
        types = [JAVA.get(a.typ, a.typ) for a in args]
        target, m = self.model.target(cls, expr, types)
        self.dependencies.append({"class": target["name"], "file": target["file"],
                                  "method": m["name"], "line": m["line"]})
        return target, m, types

    def invoke(self, expr, env):
        args = [self.expr(a, env) for a in expr["args"]]
        if "receiver" not in expr or expr["receiver"].get("name") == self.ctrl["name"]:
            return self.helper(self.ctrl, expr, args)
        cls, m, types = self.bean(self.ctrl, expr, args)
        if "Repository" in cls["attributes"] and len(args) == 1:
            return self.model.select(cls, m, args[0])
        if "Mapper" in cls["attributes"] and len(args) == 1:
            self.model.check_jackson(cls)
            require(cls["annotations"] == ["@Mapper"] and not cls["extends"]
                    and all("body" not in x for x in members(cls, "METHOD")), m, "custom mapper")
            src, dst = element(types[0]), element(m["type"])
            many = src != types[0]
            require(many == (dst != m["type"]), m, "mapper cardinality mismatch")
            if many:
                scalar = method(cls, m["name"], [src])
                require(not scalar["annotations"] and scalar["type"] == dst, scalar, "custom element mapping")
            fields = self.model.projection(src, dst, m)
            self.encoders.append({"row": src, "fields": fields})
            code = f"(JVal.arr ({args[0].code}.map encode{src}))" if many else f"(encode{src} {args[0].code})"
            return Term("JVal", code)
        impl, fn = self.model.service(self.ctrl, expr, types)
        self.dependencies.append({"class": impl["name"], "file": impl["file"],
                                  "method": fn["name"], "line": fn["line"]})
        if canonical(fn["type"]) in ("Int32", "Int64", "Bool", "String"):
            return self.helper(impl, expr, args)
        body = only_expr(fn)
        if body.get("name") == "ofNullable":
            receiver, children = call(body, "ofNullable", 1, "java.util.Optional")
            require(identifier(receiver) == "Optional" and len(args) == 1, body, "unsupported Optional")
            query = children[0]
            require(query["kind"] == "METHOD_INVOCATION" and len(query["args"]) == 1
                    and identifier(query["args"][0]) == fn["params"][0]["name"], query, "query argument")
            repo, sql, _ = self.bean(impl, query, args)
            require("Repository" in repo["attributes"], query, "repository required")
            return self.model.select(repo, sql, args[0])
        read = self.model.read(impl, fn)
        self.dependencies.append(read)
        table = read["store"]
        if read["op"] == "all":
            return Term(fn["type"], f"s.{table}.rows", table)
        code = f"(s.{table}.findFirstBy? (fun item => Int.ofNat item.{read['key']} == {args[0].code}.toInt))"
        return Term(fn["type"], code, table)

    def helper(self, cls, expr, args):
        fn = unique((f for f in members(cls, "METHOD") if f["name"] == expr["name"]
                     and [canonical(p["type"]) for p in f["params"]] == [a.typ for a in args]),
                    expr, "pure helper")
        require(fn["annotations"] in ([], ["@Override"]) and not fn.get("throws")
                and not any(p["annotations"] for p in fn["params"]), fn, "annotated helper")
        env = {p["name"]: a for p, a in zip(fn["params"], args)}
        # Pure helpers use the same statement lowering. Inline just the expression, keeping
        # assignments local. Restrict the call graph until recursive definitions are modeled.
        result_type = canonical(fn["type"])
        require(result_type in {"Int32", "Int64", "Bool", "String"}, fn, "unsupported helper result")
        self.in_helper = True
        try:
            body = self.sequence(fn.get("body", []), env)
        finally:
            self.in_helper = False
        def inline(steps):
            lets = " ".join(f"let {op['name']} := {op['value']};" for op in steps[:-1])
            last = steps[-1]
            if last["op"] == "if":
                code = f"if {last['test']} then {inline(last['yes'])} else {inline(last['no'])}"
            else:
                code = Term(last["type"], last["value"]).convert(result_type, fn).code
            return f"({lets} {code})"
        return Term(result_type, inline(body))

    def expr(self, node, env):
        def unsupported(expr, _):
            raise Unsupported(expr, "nested helper invocation")
        return pure(node, env, unsupported if self.in_helper else self.invoke)

    def value(self, node, env, out):
        if node["kind"] == "METHOD_INVOCATION" and node["name"] == "orElseThrow":
            require(not self.in_helper, node, "throwing helper")
            recv, args = call(node, "orElseThrow", 1, "java.util.Optional")
            term = self.expr(recv, env)
            require(term.typ.startswith("Optional<"), node, "expected optional")
            name = self.fresh()
            out.append(dict(op="bind", name=name, value=term.code, missing=self.model.exception(args[0]),
                            line=node["line"]))
            return Term(term.typ[9:-1], name, term.store)
        return self.expr(node, env)

    def response(self, node, env, out):
        status, body = 200, node
        if node["kind"] == "NEW_CLASS" and node.get("type", "").split("<")[0] == "ResponseEntity":
            args = node["args"]
            require(len(args) in (1, 2), node, "unsupported response constructor")
            status, body = http_status(args[-1]), args[0] if len(args) == 2 else None
        elif node["kind"] == "METHOD_INVOCATION" and node["name"] in ("build", "body", "ok"):
            name = node["name"]
            recv, args = call(node, name, int(name != "build"))
            body = args[0] if args else None
            if name != "ok":
                builder = recv.get("name")
                statuses = {"noContent": 204, "ok": 200, "badRequest": 400, "notFound": 404,
                            "accepted": 202, "internalServerError": 500}
                require(builder in statuses or builder == "status", recv, "unsupported response builder")
                recv, params = call(recv, builder, int(builder == "status"))
                status = http_status(params[0]) if params else statuses[builder]
            require(identifier(recv) == "ResponseEntity", node, "unknown response owner")
        result = {"status": status}
        if body is not None:
            val = self.value(body, env, out)
            row = element(val.typ)
            if row in self.model.types["structures"]:
                if val.typ == row:
                    result["body"] = self.model.entity_json(row, val.code, body)
                else:
                    encoded = self.model.entity_json(row, "entity", body)
                    result["body"] = f"(JVal.arr ({val.code}.map (fun entity => {encoded})))"
            else:
                result["body"] = json_scalar(val, node)
        return result

    def sequence(self, statements, env):
        """Translate remaining statements only on paths that did not return or throw."""
        env, out = env.copy(), []
        for index, stmt in enumerate(statements):
            self.steps += 1
            require(self.steps <= 2048, stmt, "method expansion limit")
            k, line = stmt["kind"], stmt["line"]
            if k == "BLOCK":
                return out + self.sequence(stmt["body"] + statements[index + 1:], env)
            if k == "IF":
                test = self.expr(stmt["test"], env).convert("Bool", stmt)
                def branch(child):
                    parts = [] if child is None else child["body"] if child["kind"] == "BLOCK" else [child]
                    return self.sequence(parts + statements[index + 1:], env)
                out.append(dict(op="if", test=test.code, yes=branch(stmt["then"]), no=branch(stmt["else"]), line=line))
                return out
            if k == "VARIABLE":
                require(stmt.get("init") and not stmt["annotations"] and stmt["name"] not in env,
                        stmt, "uninitialized, annotated or shadowed variable")
                val = self.value(stmt["init"], env, out)
                if val.typ != "JVal" and stmt["type"] not in ("var", ""):
                    val = val.convert(canonical(stmt["type"]), stmt)
                name = self.fresh()
                out.append(dict(op="let", name=name, value=val.code, type=val.typ, line=line))
                env[stmt["name"]] = Term(val.typ, name, val.store)
            elif k == "EXPRESSION_STATEMENT":
                expr = stmt["expr"]
                if expr["kind"] == "ASSIGNMENT":
                    var = identifier(expr["target"])
                    require(var in env, expr, "assignment outside local scope")
                    val = self.value(expr["expr"], env, out).convert(env[var].typ, expr)
                    name = self.fresh()
                    out.append(dict(op="let", name=name, value=val.code, type=val.typ, line=line))
                    env[var] = Term(val.typ, name, val.store)
                else:
                    require(not self.in_helper, expr, "side effect inside helper")
                    require(expr["kind"] == "METHOD_INVOCATION" and len(expr["args"]) == 1, stmt, "unknown effect")
                    arg = self.expr(expr["args"][0], env)
                    impl, m = self.model.service(self.ctrl, expr, [arg.typ])
                    require(not any(v.store and v.typ.startswith("List<") for v in env.values()),
                            stmt, "live list alias across mutation")
                    out.append(self.model.remove(impl, m, arg))
                    # A second removal of a stale reference may observe changed aliasing.
                    env = {k: Term(v.typ, v.code) if v.store == arg.store else v for k, v in env.items()}
            elif k in ("RETURN", "THROW"):
                require(stmt.get("expr"), stmt, "empty return")
                if self.in_helper:
                    require(k == "RETURN", stmt, "throwing helper")
                    value = self.expr(stmt["expr"], env)
                    return out + [dict(op="value", type=value.typ, value=value.code, line=line)]
                result = (self.model.exception(stmt["expr"]) if k == "THROW"
                          else self.response(stmt["expr"], env, out))
                out.append(dict(op="return", line=line, **result))
                return out
            else:
                raise Unsupported(stmt, f"unsupported statement {k}")
        raise Unsupported(self.ctrl, "path without response")
