"""Conservative lowering for Spring MVC controllers over in-memory Java lists."""
from __future__ import annotations

import re

from .expressions import require


def unique(items, node, what):
    matches = list(items)
    require(len(matches) == 1, node, f"expected exactly one {what}, found {len(matches)}")
    return matches[0]


def members(cls, kind):
    return [m for m in cls["members"] if m["kind"] == kind]


def method(cls, name, params):
    return unique((m for m in members(cls, "METHOD") if m["name"] == name
                   and [p["type"] for p in m["params"]] == params), cls, f"{cls['name']}.{name}{params}")


def identifier(node):
    require(node.get("kind") == "IDENTIFIER", node, "expected a simple variable")
    return node["name"]


def call(node, name, arity, owner=None):
    require(node.get("kind") == "METHOD_INVOCATION" and node["name"] == name
            and len(node["args"]) == arity and "receiver" in node,
            node, f"expected {name} with {arity} argument(s)")
    if owner:
        require(node.get("owner") == owner, node, f"unresolved or unexpected declaring class for {name}")
    return node["receiver"], node["args"]


def only_expr(m, kind="RETURN"):
    body = m.get("body", [])
    require(len(body) == 1 and body[0]["kind"] == kind, m, f"expected a single {kind} in {m['name']}")
    require(body[0]["expr"] is not None, body[0], "expected a value")
    return body[0]["expr"]


def element(typ):
    return typ.split("<", 1)[1][:-1] if typ.startswith(("List<", "Collection<")) else typ


class Bindings:
    def __init__(self, classes, types):
        self.classes = classes
        self.types = types

    def lookup(self, name, node):
        return unique((c for c in self.classes if c["name"] == name), node, f"type {name}")

    def target(self, controller, expr, args):
        """Require both a javac binding to the declared field type and a unique source declaration."""
        require(expr.get("kind") == "METHOD_INVOCATION" and "receiver" in expr, expr, "expected bean call")
        field = identifier(expr["receiver"])
        binding = unique((f for f in members(controller, "VARIABLE") if f["name"] == field),
                         expr, f"controller field {field}")
        require(not binding["init"] and (binding["annotations"] == ["@Autowired"] or
                ("final" in binding["flags"] and not binding["annotations"])),
                binding, "expected constructor-injected final field")
        interface = self.lookup(binding["type"], binding)
        require(expr.get("owner") == interface["package"] + "." + interface["name"],
                expr, f"unresolved bean method {field}.{expr['name']}")
        declaration = method(interface, expr["name"], args)
        require((not declaration["annotations"] or set(declaration["attributes"]) == {"Query"})
                and "body" not in declaration, declaration,
                "custom interface method or annotations")
        return interface, declaration

    def service(self, controller, expr, args):
        interface, declaration = self.target(controller, expr, args)
        impl = unique((c for c in self.classes if interface["name"] in c["implements"]
                       and "Service" in c["attributes"]), expr, f"@Service for {interface['name']}")
        m = method(impl, expr["name"], args)
        require(set(impl["attributes"]) == {"Service"} and not impl["extends"]
                and m["annotations"] in ([], ["@Override"]) and m["type"] == declaration["type"]
                and all(not p["annotations"] for p in m["params"]), m, "unsupported service behavior")
        return impl, m

    def store(self, impl, var, row):
        field = unique((f for f in members(impl, "VARIABLE") if f["name"] == var), impl, f"store {var}")
        require(field["type"] == f"List<{row}>" and (field["init"] or {}).get("text") == "new ArrayList<>()"
                and {"static", "final"} <= set(field["flags"]), field, "expected static final ArrayList store")
        return unique((k for k, v in self.types["state"].items()
                       if v.get("kind") == "store_table" and v["row"] == row
                       and v["store"] == f"{impl['name']}.{var}"), field, "matching P2 store")

    def exception_status(self, ex):
        require(ex["extends"] == "RuntimeException" and not ex["members"], ex, "custom exception")
        match = re.fullmatch(r"@ResponseStatus\((?:value = )?HttpStatus\.([A-Z_]+)\)",
                             " ".join(ex["annotations"]))
        statuses = {"NOT_FOUND": 404, "BAD_REQUEST": 400, "GONE": 410, "CONFLICT": 409}
        require(match and match[1] in statuses, ex, "unsupported @ResponseStatus")
        return statuses[match[1]]

    def check_jackson(self, node):
        config = unique((m for c in self.classes if "@Configuration" in c["annotations"]
                         for m in members(c, "METHOD") if m["type"] == "ObjectMapper"
                         and "@Bean" in m["annotations"]), node, "Jackson ObjectMapper bean")
        value, _ = call(only_expr(config), "findAndRegisterModules", 0)
        for name, constant in [("disable", "SerializationFeature.WRITE_DATES_AS_TIMESTAMPS"),
                               ("disable", "DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES"),
                               ("setDefaultPropertyInclusion", "Include.NON_NULL")]:
            value, args = call(value, name, 1)
            require(args[0].get("text") == constant, args[0], "unsupported Jackson configuration")
        require(value.get("text") == "new ObjectMapper()", value, "custom ObjectMapper")

    def read(self, impl, m):
        is_optional = m["type"].startswith("Optional<")
        if is_optional:
            row = m["type"][9:-1]
            require([p["type"] for p in m["params"]] == ["Long"], m, "expected Long key")
            filtered, _ = call(only_expr(m), "findFirst", 0, "java.util.stream.Stream")
            stream, args = call(filtered, "filter", 1, "java.util.stream.Stream")
            source, _ = call(stream, "stream", 0, "java.util.Collection")
            pred = args[0]
            require(pred["kind"] == "LAMBDA_EXPRESSION" and len(pred["params"]) == 1,
                    pred, "expected a single predicate")
            key, values = call(pred["body"], "equals", 1, "java.lang.Long")
            schema = self.types["structures"].get(row, {})
            field = schema.get("key", {}).get("field")
            entity = self.lookup(row, m)
            require(field and schema["fields"][field]["type"] == "Nat" and "@Data" in entity["annotations"]
                    and any(f["name"] == field and f["type"] == "Long" for f in members(entity, "VARIABLE")),
                    entity, "expected a Lombok Long key modeled as Nat")
            getter = "get" + field[0].upper() + field[1:]
            target, _ = call(values[0], getter, 0)
            require(identifier(key) == m["params"][0]["name"] and identifier(target) == pred["params"][0]
                    and not any(a["name"] == getter for a in members(entity, "METHOD")),
                    pred, "predicate must compare the argument to the generated key getter")
            action = {"op": "first_by_key", "key": field}
        else:
            row = element(m["type"])
            require(not m["params"] and m["type"] == f"List<{row}>", m, "expected list return")
            source = only_expr(m)
            action = {"op": "all"}
        return dict(action, store=self.store(impl, identifier(source), row), row=row,
                    source=impl["file"], line=m["line"])

    def remove(self, impl, m, arg):
        row = arg.typ
        require(m["type"] == "void" and arg.store, m, "expected deletion of a selected row")
        key = self.types["structures"].get(row, {}).get("key", {}).get("field")
        require(key, m, "no primary key for remove")
        rm = only_expr(m, "EXPRESSION_STATEMENT")
        store, args = call(rm, "remove", 1, "java.util.List")
        require(rm.get("signature") == "remove(java.lang.Object)" and
                identifier(args[0]) == m["params"][0]["name"] and
                self.store(impl, identifier(store), row) == arg.store, rm, "unsupported remove operation")
        entity = self.lookup(row, m)
        require("@EqualsAndHashCode(onlyExplicitlyIncluded = true)" in entity["annotations"]
                and [f["name"] for f in members(entity, "VARIABLE")
                     if "@EqualsAndHashCode.Include" in f["annotations"]] == [key]
                and not members(entity, "METHOD"), entity, "remove requires equality by key")
        return {"op": "remove_first", "key": key, "store": arg.store, "arg": arg.code, "source": impl["file"], "line": m["line"]}

    def projection(self, src, dst, parent, seen=()):
        """Validate an implicit same-name DTO mapping against both Java classes and P2."""
        require(src not in seen, parent, "recursive DTO")
        a, b = self.lookup(src, parent), self.lookup(dst, parent)
        for cls in (a, b):
            require("@Data" in cls["annotations"] and not cls["extends"] and
                    all(x in ("@Data", "@Builder", "@NoArgsConstructor", "@AllArgsConstructor",
                              "@EqualsAndHashCode(onlyExplicitlyIncluded = true)") for x in cls["annotations"])
                    and all(m["kind"] == "VARIABLE" and not m["init"] and "static" not in m["flags"]
                            and set(m["annotations"]) <= {"@NotBlank", "@EqualsAndHashCode.Include"}
                            for m in cls["members"]), cls, "unsupported DTO behavior")
        fields = {f["name"]: f["type"] for f in a["members"]}
        schema = self.types["structures"].get(src, {}).get("fields", {})
        require(set(fields) == set(schema) == {f["name"] for f in b["members"]}, a, "DTO field mismatch")
        result = []
        for f in b["members"]:
            name = f["name"]
            typ = fields[name]
            require(typ.startswith("List<") == f["type"].startswith("List<"), f, "collection mismatch")
            base, other = element(typ), element(f["type"])
            scalar = {"String": "String", "Long": "Nat", "Boolean": "Bool",
                      "LocalDate": "Nat", "OffsetDateTime": "Nat"}
            lean = scalar.get(base, base)
            if typ != base:
                lean = f"(List {lean})"
            require(schema[name]["type"] in (lean, f"(Option {lean})"), f, "P2 type mismatch")
            item = dict(name=name, lean=schema[name]["lean"], type=base, many=typ != base,
                        optional=schema[name]["type"].startswith("(Option "))
            if base in scalar:
                require(base == other, f, "implicit scalar conversion")
            else:
                item["fields"] = self.projection(base, other, a, seen + (src,))
            result.append(item)
        return result
