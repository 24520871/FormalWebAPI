"""Spring boundary rules. Keep request binding, persistence and response serialization out of Java control flow."""
import re

from gen_router import ident
from .bindings import Bindings, call, element, identifier, members, method, only_expr, unique
from .expressions import Term, Unsupported, canonical, quote, require

STATUS = {"OK": 200, "CREATED": 201, "ACCEPTED": 202, "NO_CONTENT": 204,
          "BAD_REQUEST": 400, "UNAUTHORIZED": 401, "FORBIDDEN": 403, "NOT_FOUND": 404,
          "CONFLICT": 409, "GONE": 410, "UNPROCESSABLE_ENTITY": 422,
          "INTERNAL_SERVER_ERROR": 500, "NOT_IMPLEMENTED": 501}


def http_status(node):
    if node["kind"] == "INT_LITERAL" and 100 <= node["value"] <= 599:
        return node["value"]
    value = node.get("text", "")
    require(value.startswith("HttpStatus.") and value[11:] in STATUS, node, "unknown HTTP status")
    return STATUS[value[11:]]


def route(ctrl, m, h):
    attrs = ctrl["attributes"]
    require(not ctrl["extends"] and not (attrs.keys() - {
        "RequestMapping", "RestController", "RequiredArgsConstructor", "CrossOrigin", "Tag"}),
        ctrl, "unmodeled class annotations or inheritance")
    base = attrs.get("RequestMapping", {})
    require(set(base) <= {"value", "path"}, ctrl, "unsupported class mapping")
    verb = h["verbs"][0]
    require(len(h["verbs"]) == 1, m, "multiple HTTP verbs")
    keys = m["attributes"].keys() - {"Operation", "CrossOrigin", "ResponseBody"}
    guards = keys & {"PreAuthorize", "PostAuthorize", "Secured", "RolesAllowed"}
    require(not guards, m, f"unmodeled authorization: {', '.join(sorted(guards))}")
    key = unique(keys, m, "request mapping without additional guards")
    mp = m["attributes"][key]
    require(key == verb.title() + "Mapping" or
            (key == "RequestMapping" and mp.get("method") == "RequestMethod." + verb),
            m, f"unsupported mapping or authorization: {key}")
    require(not (mp.keys() - {"value", "path", "produces", "consumes", "method"}), m, "mapping conditions")
    path = "/" + "/".join(x.strip("/") for x in (base.get("path", base.get("value", "")),
                          mp.get("path", mp.get("value", ""))) if x.strip("/"))
    require(path == h["path"] == h["code_path"], m, "route contract mismatch")


def bind_param(p, h):
    attrs = p["attributes"]
    binding = unique(attrs.keys() - {"Valid"}, p, "supported input binding")
    args = attrs[binding]
    require(binding in {"PathVariable", "RequestParam", "RequestBody"} and
            set(args) <= {"value", "name", "required", "defaultValue"}, p, f"unsupported binding {binding}")
    key = args.get("name", args.get("value", p["name"]))
    typ = canonical(p["type"])
    require(typ in {"String", "Int32", "Int64", "Bool"}, p, f"no input decoder for {p['type']}")
    require(args.get("required") != "false" or "defaultValue" in args, p, "nullable input")
    if binding == "RequestBody":
        require(typ != "String", p, "raw text bodies outside JSON model")
        source = "r.body.bind JVal.bool?" if typ == "Bool" else f"r.body.bind JVal.int? |>.bind as{typ}"
    else:
        if binding == "PathVariable":
            require(key in h["params"], p, "unbound path variable")
            source = f"PathParams.get? ps {quote(key)}"
        else:
            source = f"r.query? {quote(key)}"
        if "defaultValue" in args:
            require(binding == "RequestParam" and isinstance(args["defaultValue"], str)
                    and not re.search(r"[$#]\{|[A-Za-z_]+\.", args["defaultValue"]), p, "dynamic default")
            source = f"some (queryDefault ({source}) {quote(args['defaultValue'])})"
        if typ != "String":
            source = f"({source}).bind parse{typ}"
    return typ, source


def json_scalar(t, node):
    if t.typ in {"Int32", "Int64"}:
        return f"(JVal.int ({t.code}).toInt)"
    if t.typ in {"String", "Bool", "Nat"}:
        fn = {"String": "str", "Bool": "bool", "Nat": "int"}[t.typ]
        return f"(JVal.{fn} {t.code})"
    if t.typ == "JVal":
        return t.code
    raise Unsupported(node, f"no JSON scalar for {t.typ}")


class Spring(Bindings):
    def exception(self, expr):
        if expr["kind"] == "LAMBDA_EXPRESSION" and not expr["params"]:
            expr = expr["body"]
        if expr["kind"] == "MEMBER_REFERENCE":
            require(expr["mode"] == "NEW", expr, "unsupported exception reference")
            args = []
        else:
            require(expr["kind"] == "NEW_CLASS" and "args" in expr, expr, "expected exception constructor")
            args = expr["args"]
        name = expr["type"]
        cls = self.lookup(name, expr)
        require(cls["extends"] == "RuntimeException", cls, "unsupported exception class")
        handlers = []
        for c in self.classes:
            if not c["attributes"].keys() & {"ControllerAdvice", "RestControllerAdvice", "RestController"}:
                continue
            for m in members(c, "METHOD"):
                if m["name"] in ("handleTypeMismatch", "handleExceptionInternal"):
                    raise Unsupported(m, "custom binding error handling")
                for a in m["annotations"]:
                    if a.startswith("@ExceptionHandler"):
                        if a == f"@ExceptionHandler({name}.class)":
                            handlers.append(m)
                        elif a in ("@ExceptionHandler", "@ExceptionHandler(Exception.class)",
                                   "@ExceptionHandler(RuntimeException.class)", "@ExceptionHandler(Throwable.class)"):
                            raise Unsupported(m, "unmodeled exception advice")
        if not handlers:
            require(not args and not cls["members"], cls, "custom exception without modeled handler")
            return {"status": self.exception_status(cls)}
        m = unique(handlers, expr, "exception handler")
        require(len(args) == 1 and args[0]["kind"] == "STRING_LITERAL", expr, "dynamic exception message")
        # Spring advice building an error bean from the clock, message and WebRequest description.
        body = m.get("body", [])
        require(len(body) == 2 and body[0]["kind"] == "VARIABLE" and body[1]["kind"] == "RETURN"
                and len(m["params"]) == 2, m, "unsupported advice body")
        init, ret = body[0]["init"], body[1]["expr"]
        require(init and init.get("args") and len(init["args"]) == 3 and
                ret and ret.get("type", "").startswith("ResponseEntity") and len(ret["args"]) == 2 and
                identifier(ret["args"][0]) == body[0]["name"], m, "unsupported error response")
        date, msg, detail = init["args"]
        ex, _ = call(msg, "getMessage", 0)
        req, opts = call(detail, "getDescription", 1)
        require(date.get("text") == "new Date()" and identifier(ex) == m["params"][0]["name"]
                and identifier(req) == m["params"][1]["name"] and opts[0].get("value") == "false",
                m, "unsupported error arguments")
        dto = self.lookup(init["type"], m)
        ctor = method(dto, "<init>", ["Date", "String", "String"])
        require(len(ctor["body"]) == 3, ctor, "custom error bean")
        fields = []
        for stmt, p in zip(ctor["body"], ctor["params"]):
            assign = stmt.get("expr") or {}
            require(assign.get("kind") == "ASSIGNMENT" and identifier(assign["expr"]) == p["name"],
                    stmt, "unsupported error bean assignment")
            field = assign["target"].get("text", "").removeprefix("this.")
            getter = method(dto, "get" + field[:1].upper() + field[1:], [])
            require(identifier(only_expr(getter)) == field, getter, "custom error getter")
            fields.append(field)
        values = ["(isoMillis s.oracle.now)", quote(args[0]["value"]), '("uri=" ++ r.path)']
        pairs = ", ".join(f"({quote(k)}, JVal.str {v})" for k, v in zip(fields, values))
        return {"status": http_status(ret["args"][1]), "body": f"(JVal.obj [{pairs}])",
                "advice": m["file"], "advice_line": m["line"]}

    def table(self, row, node):
        return unique((k for k, v in self.types["state"].items() if v.get("entity") == row), node, "P2 table")

    def select(self, repo, m, term):
        query = m["attributes"].get("Query", {})
        sql = re.fullmatch(r"SELECT\s+\*\s+FROM\s+(\w+)\s+WHERE\s+(\w+)\s*=\s*\?1",
                           query.get("value", "").strip(), re.I)
        require(sql and query.get("nativeQuery") == "true" and len(m["params"]) == 1,
                m, f"unsupported repository call {repo['name']}.{m['name']}")
        row = element(m["type"])
        table = self.table(row, m)
        schema = self.types["structures"][row]
        require(self.types["state"][table]["table"].lower() == sql[1].lower(), m, "SQL table mismatch")
        entity = self.lookup(row, m)
        cols = []
        for f in members(entity, "VARIABLE"):
            for attr in ("Column", "JoinColumn"):
                if f["attributes"].get(attr, {}).get("name") == sql[2]:
                    cols.append(f)
        column = unique(cols, m, "SQL column")
        f = schema["fields"].get(column["name"], {})
        require(f.get("type") == term.typ == "String", m, "column type not supported")
        pred = f"(fun item => item.{ident(f['lean'])} == {term.code})"
        if row != m["type"]:
            return Term(m["type"], f"(s.{table}.rows.filter {pred})")
        require(column["attributes"].get("Column", {}).get("unique") == "true", m, "nonunique scalar query")
        return Term(f"Optional<{row}>", f"(s.{table}.rows.find? {pred})")

    def entity_json(self, row, var, parent, seen=()):
        require(row not in seen and row in self.types["structures"], parent, "recursive or unknown entity")
        cls = self.lookup(row, parent)
        require("Entity" in cls["attributes"], cls, "expected entity")
        fields = self.types["structures"][row]["fields"]
        pairs = []
        for getter in members(cls, "METHOD"):
            if "public" not in getter["flags"] or getter["params"] or "static" in getter["flags"]:
                continue
            name = getter["name"]
            require(not name.startswith("is"), getter, "unsupported boolean getter")
            if not name.startswith("get") or len(name) == 3:
                continue
            require(not getter["annotations"], getter, "annotated getter")
            expr = only_expr(getter)
            prop = name[3].lower() + name[4:]
            if expr["kind"] == "METHOD_INVOCATION":
                ref = expr.get("receiver", {}).get("text", "").removeprefix("this.")
                field = fields.get(ref, {})
                fk = re.fullmatch(r"foreign key -> (\w+)\.(\w+)", field.get("note", ""))
                require(fk and not expr["args"] and expr["name"] == "get" + fk[2][:1].upper() + fk[2][1:],
                        expr, "unsupported derived getter")
                target = method(self.lookup(fk[1], getter), expr["name"], [])
                require(identifier(only_expr(target)) == fk[2], target, "custom foreign key getter")
            else:
                ref = identifier(expr)
                field = fields.get(ref, {})
            if "omitted" in field:
                rel = unique((x for x in members(cls, "VARIABLE") if x["name"] == ref), getter, "relation")
                inv = rel["attributes"].get("OneToMany", {}).get("mappedBy")
                child = rel["type"].split("<")[-1].rstrip(">")
                fld = self.types["structures"].get(child, {}).get("fields", {}).get(inv, {})
                fk = re.fullmatch(r"foreign key -> (\w+)\.(\w+)", fld.get("note", ""))
                require(fk and fk[1] == row and fk[2] in fields and "lean" in fields[fk[2]],
                        getter, "unsupported inverse relation")
                table = self.table(child, getter)
                join = f"fun child => child.{fld['lean']} == {var}.{fields[fk[2]]['lean']}"
                child_json = self.entity_json(child, "child", getter, seen + (row,))
                val = f"JVal.arr ((s.{table}.rows.filter ({join})).map (fun child => {child_json}))"
            else:
                require("lean" in field and (field["type"] in ("String", "Nat", "(Option String)")),
                        getter, f"unsupported property {prop}")
                code = f"{var}.{field['lean']}"
                val = (f"(({code}.map JVal.str).getD JVal.null)" if field["type"] == "(Option String)"
                       else json_scalar(Term(field["type"], code), getter))
            pairs.append(f"({quote(prop)}, {val})")
        require(pairs, cls, "no entity properties")
        return "(JVal.obj [" + ", ".join(pairs) + "])"
