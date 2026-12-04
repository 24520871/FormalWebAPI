#!/usr/bin/env python3
"""P2 — generate WebApiBench/<ApiId>/Types.lean from raw/<sample>/facts.json. Deterministic, no LLM.

Types.lean holds the *shape of the data* of one sample and nothing else: row structures for entities,
enums, payload (DTO) structures, key instances, and the sample's `State`. It is imported by both Spec.lean
(session A) and Impl.lean (session B), so it must contain no behaviour.

Mapping rules (recorded as ASSUMPTIONs in the generated file):
  * integral types -> Int; keys and foreign keys -> Nat (or String for string keys); Boolean -> Bool;
    String/char/UUID/URI -> String; decimals (double, BigDecimal, ...) -> Int (not modelled exactly);
    dates and times -> Nat (epoch milliseconds); List/Set/Collection<X> -> List X; Map<K,V> -> List (K × V);
    Optional<X> -> Option X; enums of the sample -> generated `inductive`; any other type -> JVal.
  * nullability: Java reference types are `Option` unless @Id, @NotNull/@NotBlank/@NotEmpty,
    @Column(nullable=false), @JoinColumn(nullable=false) or optional=false; primitives are not; Kotlin follows `?`;
    collections are never `Option` (null is treated as empty).
  * relations: owning @ManyToOne/@OneToOne become a foreign key `<field>Id`; owning @ManyToMany and
    unidirectional @OneToMany become `<field>Ids : List Nat`; inverse sides (mappedBy) are omitted;
    @Transient fields of entities are omitted; superclass fields (@MappedSuperclass, DTO bases) are inlined.
  * keys: @Id + @GeneratedValue on an integral field -> `AutoId` (0 = not assigned yet); other @Id -> `HasKey`;
    rows of an in-memory store use their `id` field as key.
  * State = one `Table` per entity + in-memory stores + `sessions : Sessions` + `oracle : Oracle`.

Usage:
  python pipeline/scripts/gen_types.py --raw blogapi-AlbumController [--build]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TYPES_VERSION = "types/v1"

INTEGRAL = {"long", "int", "short", "byte", "Long", "Integer", "Short", "Byte", "BigInteger", "Int", "UInt", "ULong",
            "AtomicLong", "AtomicInteger"}
DECIMAL = {"double", "float", "Double", "Float", "BigDecimal", "Number"}
BOOLEAN = {"boolean", "Boolean"}
STRING = {"String", "char", "Character", "Char", "UUID", "URI", "URL", "CharSequence", "Locale", "Currency"}
TIME = {"LocalDate", "LocalDateTime", "LocalTime", "Instant", "Date", "OffsetDateTime", "ZonedDateTime", "Timestamp",
        "Calendar", "Duration", "Period", "OffsetTime", "Year", "YearMonth"}
LIST = {"List", "Set", "Collection", "Iterable", "ArrayList", "LinkedList", "HashSet", "LinkedHashSet", "TreeSet",
        "SortedSet", "MutableList", "MutableSet", "Array", "Queue", "Deque", "Stream", "Page", "Slice"}
MAP = {"Map", "HashMap", "LinkedHashMap", "TreeMap", "SortedMap", "MutableMap", "ConcurrentHashMap", "ConcurrentMap"}
OPTIONAL = {"Optional"}
JSONISH = {"Object", "Any", "JsonNode", "ObjectNode", "JSONObject", "Map.Entry"}
PRIMITIVE = {"long", "int", "short", "byte", "boolean", "double", "float", "char"}
NOT_NULL = {"NotNull", "NotBlank", "NotEmpty", "NonNull", "Nonnull"}

LEAN_KEYWORDS = {
    "abbrev", "at", "attribute", "axiom", "break", "by", "calc", "catch", "class", "continue", "deriving", "do",
    "else", "end", "example", "exists", "extends", "finally", "for", "forall", "from", "fun", "have", "if",
    "import", "in", "include", "inductive", "infix", "instance", "let", "local", "macro", "match", "mutual",
    "namespace", "nomatch", "nofun", "noncomputable", "notation", "obtain", "omit", "opaque", "open", "partial",
    "prefix", "private", "protected", "rec", "return", "scoped", "section", "set_option", "show", "structure",
    "suffices", "syntax", "then", "theorem", "this", "try", "unless", "universe", "variable", "where", "with",
    "Type", "Prop", "Sort", "true", "false", "mut"}
RESERVED_TYPES = {"JVal", "Method", "Request", "Response", "Status", "Route", "PathParams", "Table", "HasKey",
                  "AutoId", "Principal", "Sessions", "Oracle", "State", "Option", "List", "String", "Nat", "Int",
                  "Bool", "Prod", "Unit", "Id"}


def camel(s: str) -> str:
    return "".join(p[:1].upper() + p[1:] for p in re.split(r"[^0-9A-Za-z]+", s) if p)


def lower_camel(s: str) -> str:
    if re.fullmatch(r"[A-Z0-9_]+", s):                           # CONTACTS, ID_GENERATOR
        parts = [p for p in s.lower().split("_") if p]
        return parts[0] + "".join(p.capitalize() for p in parts[1:]) if parts else s
    return s[:1].lower() + s[1:]


TRANSLIT = {"ø": "o", "Ø": "O", "æ": "ae", "Æ": "AE", "å": "a", "Å": "A", "ß": "ss", "ð": "d", "Ð": "D", "þ": "th",
            "Þ": "Th", "đ": "d", "Đ": "D", "ł": "l", "Ł": "L", "œ": "oe", "Œ": "OE"}


def ascii_name(name: str) -> str:
    """ASCII identifier for a type name (Lean identifiers outside «» are ASCII letters/digits/_ here)."""
    import unicodedata
    s = "".join(TRANSLIT.get(c, c) for c in name)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = re.sub(r"[^A-Za-z0-9_]", "_", s)
    return s if re.match(r"[A-Za-z_]", s) else "T" + s


def ident(name: str) -> str:
    return f"«{name}»" if name in LEAN_KEYWORDS or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_']*", name) else name


# ---------------------------------------------------------------- source type parsing

def parse_type(t: str):
    """'java.util.Map<String,List<Foo>>?' -> ('Map', [('String', []), ('List', [('Foo', [])])], nullable)."""
    t = t.strip()
    nullable = t.endswith("?")
    t = t.rstrip("?")
    t = re.sub(r"^\?\s*(extends|super)\s*", "", t)               # wildcards
    t = re.sub(r"@\w+(\([^)]*\))?", "", t)                        # type-use annotations
    if t.endswith("[]"):
        inner = parse_type(t[:-2])
        return ("Array", [inner[:2]], nullable)
    m = re.match(r"([\w.]+)\s*(?:<(.*)>)?$", t)
    if not m:
        return (t, [], nullable)
    name = m.group(1).split(".")[-1]
    args = []
    if m.group(2):
        depth, cur = 0, ""
        for ch in m.group(2):
            if ch == "<":
                depth += 1
            elif ch == ">":
                depth -= 1
            if ch == "," and depth == 0:
                args.append(cur)
                cur = ""
            else:
                cur += ch
        if cur.strip():
            args.append(cur)
    return (name, [parse_type(a)[:2] for a in args if a.strip()], nullable)


class Gen:
    def __init__(self, facts: dict, api: str):
        self.facts = facts
        self.api = api
        self.kotlin = any(n["file"].endswith(".kt") for n in facts["nodes"])
        ents = facts["entities"]
        self.tables = {k: v for k, v in ents.items() if v["kind"] in ("entity", "document")}
        self.structs = {}            # java name -> lean name, for every generated structure
        self.enums = {k: v for k, v in facts.get("enums", {}).items() if v["constants"]}
        self.assumptions: list[str] = []
        self.skipped: dict[str, str] = {}
        self.unknown: set[str] = set()
        self.lean_name, taken = {}, set()
        for k in sorted(list(ents) + list(self.enums)):
            n = ascii_name(k[:1].upper() + k[1:])
            n += "Row" if n in RESERVED_TYPES else ""
            while n in taken:
                n += "_"
            taken.add(n)
            self.lean_name[k] = n
        store_elems = {}
        for st in facts["in_memory_stores"]:
            n, a, _ = parse_type(st["type"])
            if st["role"] == "table" and n in LIST and a:
                store_elems[a[0][0]] = st
        self.store_elems = store_elems

    # -------------------------------------------------- fields
    def all_fields(self, name: str, seen=None) -> list[dict]:
        """Fields including those of known superclasses (superclass fields first)."""
        seen = seen or set()
        if name in seen or name not in self.facts["entities"]:
            return []
        seen.add(name)
        e = self.facts["entities"][name]
        out = []
        for sup in e.get("extends", []):
            if sup in self.facts["entities"]:
                out += self.all_fields(sup, seen)
        own = {f["name"] for f in e["fields"]}
        return [f for f in out if f["name"] not in own] + e["fields"]

    def key_field(self, name: str):
        fs = self.all_fields(name)
        k = next((f for f in fs if f.get("id")), None)
        if k is None and name in self.store_elems:
            k = next((f for f in fs if f["name"] == "id"), None)
        return k

    def lean_type(self, node, ctx: str) -> str:
        """Lean type of a parsed source type (without the nullability wrapper)."""
        name, args = node
        if name in INTEGRAL:
            return "Int"
        if name in DECIMAL:
            self.assume("decimal numbers (double, float, BigDecimal) are modelled as Int")
            return "Int"
        if name in BOOLEAN:
            return "Bool"
        if name in STRING:
            return "String"
        if name in TIME:
            self.assume("dates and times are Nat (epoch milliseconds)")
            return "Nat"
        if name in LIST:
            if name == "Array" and args and args[0][0] == "byte":
                return "String"
            return f"(List {self.lean_type(args[0], ctx)})" if args else "(List JVal)"
        if name in MAP:
            if len(args) == 2:
                return f"(List ({self.lean_type(args[0], ctx)} × {self.lean_type(args[1], ctx)}))"
            return "(List (String × JVal))"
        if name in OPTIONAL:
            return f"(Option {self.lean_type(args[0], ctx)})" if args else "(Option JVal)"
        if name in self.enums or name in self.structs:
            return self.lean_name[name]
        if name not in JSONISH:
            self.unknown.add(name)
        return "JVal"

    def nullable(self, f: dict, node_nullable: bool, java_name: str) -> bool:
        anns = {a["name"] for a in f.get("annotations", [])}
        src = self.facts["entities"][java_name]["file"]
        base = parse_type(f["type"])[0]
        if base in LIST or base in MAP or base in OPTIONAL:
            return False
        if src.endswith(".kt"):
            return node_nullable
        if base in PRIMITIVE or anns & NOT_NULL:
            return False
        if (f.get("column") or {}).get("nullable") == "false" or (f.get("join_column") or {}).get("nullable") == "false":
            return False
        if (f.get("relation") or {}).get("optional") == "false":
            return False
        return True

    def fields_lean(self, name: str) -> list[dict]:
        """[{java, lean, type, note}] for structure `name`."""
        out = []
        is_table = name in self.tables
        key = self.key_field(name)
        for f in self.all_fields(name):
            fname = f["name"]
            rel = f.get("relation")
            if is_table and "Transient" in f.get("jpa", []):
                out.append({"java": fname, "omit": "@Transient (not persisted)"})
                continue
            if rel and is_table:
                tgt = rel["target"]
                if rel.get("mappedBy"):
                    out.append({"java": fname, "omit": f"inverse side of {rel['kind']} (mappedBy={rel['mappedBy']}); "
                                                       f"derived from the foreign key in {tgt}"})
                    continue
                # referenced column: @JoinColumn(referencedColumnName=...) if given, else the target's key
                ref = (f.get("join_column") or {}).get("referencedColumnName")
                tfields = self.all_fields(tgt) if tgt in self.facts["entities"] else []
                rf = next((x for x in tfields if ref and (x["name"] == ref or (x.get("column") or {}).get("name") == ref)), None)
                if rf is None:
                    rf = self.key_field(tgt) if tgt in self.facts["entities"] else None
                    suffix = "Id"
                else:
                    suffix = rf["name"][:1].upper() + rf["name"][1:]
                tk = "String" if rf and parse_type(rf["type"])[0] in STRING else "Nat"
                target_col = f"{tgt}.{rf['name']}" if rf else tgt
                if rel["kind"] in ("ManyToOne", "OneToOne"):
                    nn = self.nullable(f, False, name)
                    out.append({"java": fname, "lean": ident(fname + suffix), "type": f"(Option {tk})" if nn else tk,
                                "note": f"foreign key -> {target_col}"})
                    self.assume("owning @ManyToOne/@OneToOne relations are foreign keys `<field>Id` (or `<field><Column>` "
                                "when @JoinColumn(referencedColumnName) names another column); inverse sides (mappedBy) are omitted")
                else:
                    stem = fname[:-1] if len(fname) > 3 and fname.endswith("s") and not fname.endswith("ss") else fname
                    out.append({"java": fname, "lean": ident(stem + "Ids"), "type": f"(List {tk})",
                                "note": f"{rel['kind']} -> {target_col} (join table)"})
                    self.assume("owning @ManyToMany / unidirectional @OneToMany are id lists `<field>Ids`")
                continue
            node = parse_type(f["type"])
            if key is not None and f is key:
                kt = "String" if node[0] in STRING else "Nat"
                out.append({"java": fname, "lean": ident(fname), "type": kt, "note": "key"})
                continue
            lt = self.lean_type(node[:2], name)
            if self.nullable(f, node[2], name):
                lt = f"(Option {lt})"
                self.assume("Java reference fields without @Id/@NotNull/@NotBlank/@NotEmpty/nullable=false are `Option`; "
                            "collections are never `Option` (null = empty)")
            out.append({"java": fname, "lean": ident(fname), "type": lt})
        # a generated foreign-key name may collide with a declared field (e.g. `user` -> `userId` next to `userId`)
        seen = set()
        for x in out:
            if "lean" not in x:
                continue
            base = x["lean"]
            while x["lean"] in seen:
                x["lean"] = ident(base.strip("«»") + "Ref")
                base = x["lean"]
            seen.add(x["lean"])
        return out

    def assume(self, s: str) -> None:
        if s not in self.assumptions:
            self.assumptions.append(s)

    # -------------------------------------------------- which structures
    def plan(self) -> None:
        ents = self.facts["entities"]
        for k, v in sorted(ents.items()):
            if v["kind"] == "mapped_superclass":
                self.skipped[k] = "@MappedSuperclass: fields inlined into subclasses"
            elif v.get("generic"):
                self.skipped[k] = "generic class: not generated (use JVal)"
            elif not self.all_fields(k):
                self.skipped[k] = "no instance fields"
            else:
                self.structs[k] = self.lean_name[k]

    def order(self) -> list[str]:
        """Structures in dependency order; a field that would close a cycle is turned into JVal."""
        deps = {}
        for k in self.structs:
            names = set()
            for f in self.all_fields(k):
                if f.get("relation") and k in self.tables:
                    continue
                names |= set(re.findall(r"[A-Za-z_]\w*", f["type"]))
            deps[k] = sorted(n for n in names if n in self.structs)
        order, state = [], {}
        self.cycle_edges = set()          # (k, d): field of k referring to d is turned into JVal (incl. k == d)

        def visit(k):
            state[k] = 1
            for d in deps[k]:
                if state.get(d) == 1:
                    self.cycle_edges.add((k, d))
                elif d not in state:
                    visit(d)
            state[k] = 2
            order.append(k)
        for k in sorted(self.structs):
            if k not in state:
                visit(k)
        return order

    # -------------------------------------------------- emit
    def generate(self) -> tuple[str, dict]:
        self.plan()
        order = self.order()
        L, mapping = [], {"lean_api_id": self.api, "module": f"WebApiBench.{self.api}.Types", "structures": {},
                          "enums": {}, "state": {}, "skipped": {}}
        # enums
        for k in sorted(self.enums):
            ln = self.lean_name[k]
            cs = self.enums[k]["constants"]
            L.append(f"/-- enum `{k}` ({self.enums[k]['file']}) -/")
            L.append(f"inductive {ln} where")
            L += [f"  | {ident(c)}" for c in cs]
            L.append("  deriving Repr, DecidableEq, Inhabited\n")
            mapping["enums"][k] = {"lean": ln, "constants": cs}
        # structures
        keyinst = []
        for k in order:
            ln = self.structs[k]
            e = self.facts["entities"][k]
            fl = self.fields_lean(k)
            for (a, b) in self.cycle_edges:
                if a == k:
                    for x in fl:
                        if "type" in x and re.search(r"\b" + re.escape(self.structs[b]) + r"\b", x["type"]):
                            x["type"] = re.sub(r"\b" + re.escape(self.structs[b]) + r"\b", "JVal", x["type"])
                            what = "self-reference" if a == b else f"cycle with {b}"
                            x["note"] = (x.get("note", "") + f"; {what} broken as JVal").strip("; ")
                            self.assume("a field that would make a structure recursive (itself or mutually) is JVal")
            kind = {"entity": "table row", "document": "document row", "embeddable": "embeddable", "dto": "payload"}[e["kind"]]
            extra = f", table `{e['table']}`" if e.get("table") else ""
            L.append(f"/-- {kind} `{k}` ({e['file']}{extra}) -/")
            L.append(f"structure {ln} where")
            kept = [x for x in fl if "lean" in x]
            for x in kept:
                note = f"  -- {x['note']}" if x.get("note") else ""
                L.append(f"  {x['lean']} : {x['type']}{note}")
            for x in fl:
                if "omit" in x:
                    L.append(f"  -- omitted `{x['java']}`: {x['omit']}")
            L.append("  deriving Repr, DecidableEq, Inhabited\n")
            mapping["structures"][k] = {"lean": ln, "kind": e["kind"], "file": e["file"],
                                        "fields": {x["java"]: ({"lean": x["lean"].strip("«»"), "type": x["type"],
                                                                **({"note": x["note"]} if x.get("note") else {})}
                                                               if "lean" in x else {"omitted": x["omit"]}) for x in fl}}
            key = self.key_field(k) if (k in self.tables or k in self.store_elems) else None
            if key is not None:
                kf = next(x for x in kept if x["java"] == key["name"])
                gen = key.get("generated") or (k in self.store_elems)
                if kf["type"] == "Nat" and gen:
                    keyinst += [f"instance : AutoId {ln} where", f"  key := {ln}.{kf['lean']}",
                                f"  withId r i := {{ r with {kf['lean']} := i }}", ""]
                    mapping["structures"][k]["key"] = {"field": key["name"], "auto": True}
                    if k in self.store_elems:
                        self.assume(f"rows of in-memory store `{self.store_elems[k]['name']}` are keyed by their `id` field "
                                    "(AutoId, 0 = not assigned)")
                else:
                    keyinst += [f"instance : HasKey {ln} {kf['type']} := ⟨{ln}.{kf['lean']}⟩", ""]
                    mapping["structures"][k]["key"] = {"field": key["name"], "auto": False}
        L += keyinst
        # state
        S = ["/-- State of the sample: one table per entity, the in-memory stores, sessions and the oracle. -/",
             "structure State where"]
        used = set()
        for k in sorted(self.tables):
            if k not in self.structs:
                continue
            fn = lower_camel(self.structs[k]) + "Table"
            used.add(fn)
            S.append(f"  {ident(fn)} : Table {self.structs[k]} := {{}}")
            mapping["state"][fn] = {"kind": "table", "entity": k, "table": self.tables[k].get("table")}
        for st in self.facts["in_memory_stores"]:
            fn = lower_camel(ascii_name(st["name"]))
            if fn in used:
                fn = lower_camel(st["class"]) + st["name"].title().replace("_", "")
            used.add(fn)
            n, a, _ = parse_type(st["type"])
            if st["role"] == "counter":
                S.append(f"  {ident(fn)} : Nat := 0  -- counter `{st['class']}.{st['name']}` ({st['type']})")
                mapping["state"][fn] = {"kind": "counter", "store": f"{st['class']}.{st['name']}"}
            elif n in LIST and a and a[0][0] in self.structs and self.key_field(a[0][0]) is not None:
                S.append(f"  {ident(fn)} : Table {self.structs[a[0][0]]} := {{}}  -- store `{st['class']}.{st['name']}`")
                mapping["state"][fn] = {"kind": "store_table", "store": f"{st['class']}.{st['name']}", "row": a[0][0]}
            else:
                lt = self.lean_type((n, a), "State")
                S.append(f"  {ident(fn)} : {lt} := default  -- store `{st['class']}.{st['name']}` ({st['type']})")
                mapping["state"][fn] = {"kind": "store", "store": f"{st['class']}.{st['name']}", "type": lt}
        S += ["  sessions : Sessions := {}", "  oracle : Oracle := {}", "  deriving Repr, DecidableEq, Inhabited"]
        mapping["state"]["sessions"] = {"kind": "sessions"}
        mapping["state"]["oracle"] = {"kind": "oracle"}
        L += S
        if self.unknown:
            self.assume("types not available in the sample are JVal: " + ", ".join(sorted(self.unknown)))
        for k, why in sorted(self.skipped.items()):
            mapping["skipped"][k] = why
        mapping["assumptions"] = self.assumptions
        return "\n".join(L), mapping


def render(sample: str, facts: dict, facts_sha: str, api: str, body: str, mapping: dict) -> str:
    hdr = [
        "/-",
        f"  GENERATED by pipeline/scripts/gen_types.py ({TYPES_VERSION}) from raw/{sample}/facts.json",
        f"  ({facts['facts_version']}, sha256 {facts_sha[:16]}). Do not edit by hand: regenerate.",
        "",
        "  Data shapes of the sample, shared by Spec.lean (session A) and Impl.lean (session B).",
        "  No behaviour: only structures, enums, key instances and the State.",
        "",
        "  ASSUMPTIONS",
        *[f"  - {a}" for a in mapping["assumptions"]],
    ]
    if mapping["skipped"]:
        hdr += ["", "  NOT GENERATED", *[f"  - {k}: {v}" for k, v in mapping["skipped"].items()]]
    hdr += ["-/", "import WebApiBench.Common", "", f"namespace WebApiBench.{api}", "open WebApiBench", ""]
    return "\n".join(hdr) + "\n" + body + f"\n\nend WebApiBench.{api}\n"


def generate(sample: str, raw_root: Path | None = None, lean_root: Path | None = None) -> tuple[Path, dict]:
    raw_root = raw_root or ROOT / "raw"
    fp = raw_root / sample / "facts.json"
    facts = json.loads(fp.read_text(encoding="utf-8"))
    man_p = raw_root / sample / "manifest.json"
    api = json.loads(man_p.read_text(encoding="utf-8"))["lean_api_id"] if man_p.exists() else camel(sample)
    g = Gen(facts, api)
    body, mapping = g.generate()
    sha = hashlib.sha256(fp.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    mapping.update({"types_version": TYPES_VERSION, "facts_sha256": sha})
    out = (lean_root or ROOT / "WebApiBench") / api / "Types.lean"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(sample, facts, sha, api, body, mapping), encoding="utf-8")
    (raw_root / sample / "types.json").write_text(json.dumps(mapping, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return out, mapping


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--raw", required=True, action="append", help="sample id under raw/ (repeatable)")
    ap.add_argument("--build", action="store_true", help="compile the generated file afterwards")
    ap.add_argument("--raw-root", help="directory holding the samples (default: raw/)")
    ap.add_argument("--lean-root", help="directory for <ApiId>/Types.lean (default: WebApiBench/); "
                                        "outside the repo the file is checked with `lake env lean`")
    args = ap.parse_args()
    ok = True
    for s in args.raw:
        out, m = generate(s, Path(args.raw_root).resolve() if args.raw_root else None,
                          Path(args.lean_root).resolve() if args.lean_root else None)
        print(f"{s}: {len(m['structures'])} structures, {len(m['enums'])} enums, {len(m['state'])} state fields, "
              f"{len(m['skipped'])} skipped, {len(m['assumptions'])} assumptions -> {out}")
        if args.build:
            cmd = ["lake", "env", "lean", str(out)] if args.lean_root else ["lake", "build", m["module"]]
            p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
            print("  lake build:", "OK" if p.returncode == 0 else "FAILED")
            if p.returncode:
                ok = False
                print("\n".join(l for l in (p.stdout + p.stderr).splitlines() if "error" in l)[:3000])
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
