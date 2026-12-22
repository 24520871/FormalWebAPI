#!/usr/bin/env python3
"""P1 — extract machine-checkable facts for one sample (one controller module) -> facts.json.

Deterministic, regex-based, no LLM. Facts are *hints*: a translator may confirm or correct them.
Uses the shared slicer (jslice.py, same code as dataset_selection tier 2b) and additionally records:
  * nodes (one per source file) classified as controller / service / repository / entity / ...
  * dependency edges between files and a topological order of translation units (SCCs merged)
  * entities (fields + JPA/validation annotations), repositories (custom methods, @Query, derived queries)
  * in-memory stores (static collections, id counters), exceptions + @ResponseStatus,
    exception handlers (@ControllerAdvice / ExceptionMapper), security config, oracles (time/random/UUID)
  * endpoint mappings (verb, path, params) joined with dataset_selection/endpoints.csv when available

Usage:
  python pipeline/scripts/facts.py --module blogapi:AlbumController [--emb D:/.../EMB] [--out FILE]
  python pipeline/scripts/facts.py --raw spring-rest-example [--controller ProjectController] [--out FILE]
"""
from __future__ import annotations

import argparse
import collections as C
import csv
import datetime as dt
import heapq
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "dataset_selection" / "scripts"))
import jslice as J                     # noqa: E402
from jslice import F                   # noqa: E402
import scan_sources                    # noqa: E402  (controller mapping scanner, dataset_selection)

FACTS_VERSION = "facts/v4"
DS = ROOT / "dataset_selection"

# ---------------------------------------------------------------- small helpers

def ann_list(text: str) -> list[dict]:
    """Annotations in `text` (comment-free): [{name, args}] with balanced-paren args."""
    out, i = [], 0
    for m in re.finditer(r'@([\w.]+)', text):
        if m.start() < i:
            continue
        name, k, args = m.group(1).split('.')[-1], m.end(), ''
        if k < len(text) and text[k] == '(':
            e = scan_sources.balanced(text, k)
            args, i = text[k + 1:e - 1].strip(), e
        out.append({"name": name, "args": args})
    return out


def split_top(s: str, sep: str = ',') -> list[str]:
    parts, d, cur, q = [], 0, '', None
    for ch in s:
        if q:
            cur += ch
            if ch == q:
                q = None
            continue
        if ch in '"\'':
            q = ch
        elif ch in '(<[{':
            d += 1
        elif ch in ')>]}':
            d -= 1
        if ch == sep and d == 0:
            parts.append(cur)
            cur = ''
        else:
            cur += ch
    if cur.strip():
        parts.append(cur)
    return [p.strip() for p in parts]


def kv(args: str, key: str):
    m = re.search(r'\b' + key + r'\s*=\s*("([^"]*)"|[\w.]+)', args)
    if not m:
        return None
    return m.group(2) if m.group(2) is not None else m.group(1)


HTTP_STATUS = {
    'OK': 200, 'CREATED': 201, 'ACCEPTED': 202, 'NO_CONTENT': 204, 'MOVED_PERMANENTLY': 301, 'FOUND': 302,
    'NOT_MODIFIED': 304, 'BAD_REQUEST': 400, 'UNAUTHORIZED': 401, 'PAYMENT_REQUIRED': 402, 'FORBIDDEN': 403,
    'NOT_FOUND': 404, 'METHOD_NOT_ALLOWED': 405, 'NOT_ACCEPTABLE': 406, 'CONFLICT': 409, 'GONE': 410,
    'PRECONDITION_FAILED': 412, 'PAYLOAD_TOO_LARGE': 413, 'UNSUPPORTED_MEDIA_TYPE': 415,
    'UNPROCESSABLE_ENTITY': 422, 'LOCKED': 423, 'TOO_MANY_REQUESTS': 429, 'INTERNAL_SERVER_ERROR': 500,
    'NOT_IMPLEMENTED': 501, 'BAD_GATEWAY': 502, 'SERVICE_UNAVAILABLE': 503,
}
STATUS_RX = re.compile(r'(?:HttpStatus|Status|Response\.Status)\.(' + '|'.join(HTTP_STATUS) + r')\b')


def statuses(text: str) -> list[int]:
    return sorted({HTTP_STATUS[m] for m in STATUS_RX.findall(text)})


# ---------------------------------------------------------------- class-level view of a file

CLASS_HDR = re.compile(r'\b(class|interface|object|record|enum)\s+(\w+)')


class Decl:
    """First top-level type declaration of a file: name, keyword, header text, annotations, body span."""

    def __init__(self, f: F):
        self.f = f
        m = CLASS_HDR.search(f.clean)
        self.ok = bool(m)
        if not m:
            return
        self.kw, self.name = m.group(1), m.group(2)
        pre = f.nocomment[:m.start()]
        imp_end = max([x.end() for x in re.finditer(r'^\s*(import|package)\s.*$', pre, re.M)] or [0])
        self.annotations = ann_list(pre[imp_end:])
        hdr_end = len(f.clean)
        bm = re.search(r'[{]', f.clean[m.end():])
        # Kotlin primary constructor may contain '{' only inside default values; good enough as a hint.
        if bm:
            hdr_end = m.end() + bm.start()
        self.header = f.nocomment[m.start():hdr_end]
        self.body_start = hdr_end
        self.body_end = f.balanced(hdr_end, '{', '}') if bm else hdr_end
        self.supers = re.findall(r'\b([A-Z]\w*)\b(?:<([^>{]*)>)?', self.header[len(m.group(0)):])

    def has(self, *names) -> bool:
        return any(a["name"] in names for a in self.annotations)

    def ann(self, name):
        return next((a for a in self.annotations if a["name"] == name), None)

    def members(self) -> list[tuple[int, int, str]]:
        """Segments at brace depth 1 of the body, split at ';' '{' '}': (start, end, clean text)."""
        t, out, d, seg = self.f.clean, [], 0, self.body_start + 1
        for i in range(self.body_start, self.body_end):
            ch = t[i]
            if ch == '{':
                if d == 1:
                    out.append((seg, i, t[seg:i]))
                d += 1
                if d == 2:
                    seg = None
            elif ch == '}':
                d -= 1
                if d == 1:
                    seg = i + 1
            elif ch == ';' and d == 1:
                out.append((seg, i, t[seg:i]))
                seg = i + 1
        return [x for x in out if x[0] is not None]


REPO_BASE = re.compile(r'^(JpaRepository|CrudRepository|PagingAndSortingRepository|ListCrudRepository|ListPagingAndSortingRepository|MongoRepository|ReactiveCrudRepository|ReactiveMongoRepository|R2dbcRepository|Repository|JpaSpecificationExecutor|QuerydslPredicateExecutor|RevisionRepository)$')
KIND_RANK = {"enum": 0, "embeddable": 1, "mapped_superclass": 1, "entity": 1, "document": 1, "dto": 2, "exception": 2, "repository": 3,
             "security_component": 4, "security_config": 4, "component": 5, "service": 6,
             "exception_handler": 7, "controller": 8, "other": 9}
# Role of a node kind in a translation (labels kept from the removed WFD pipeline).
STAGE = {"enum": "P2_types", "embeddable": "P2_types", "mapped_superclass": "P2_types", "entity": "P2_types",
         "document": "P2_types", "dto": "P2_types",
         "exception": "P3_context", "exception_handler": "P3_context", "security_config": "P3_context",
         "security_component": "P3_context", "repository": "P4_translate", "component": "P4_translate",
         "service": "P4_translate", "controller": "P4_translate", "other": "P4_translate"}


def classify(f: F, d: Decl) -> str:
    if not d.ok:
        return "other"
    sup = [s for s, _ in d.supers]
    txt = f.clean
    if d.has('ControllerAdvice', 'RestControllerAdvice') or 'ExceptionMapper' in sup:
        return "exception_handler"          # checked first: advice classes are sometimes also @RestController
    if d.has('RestController', 'Controller', 'Path') or (re.search(r'@(GET|POST|PUT|DELETE|PATCH)\b', txt) and 'ws.rs' in ' '.join(f.imports)):
        return "controller"
    if d.has('EnableWebSecurity') or 'WebSecurityConfigurerAdapter' in sup or re.search(r'\bSecurityFilterChain\b', txt):
        return "security_config"
    if J.SEC_COMPONENT.fullmatch(d.name) or any(s in ('OncePerRequestFilter', 'GenericFilterBean', 'Filter', 'AuthenticationProvider', 'UserDetailsService', 'AuthenticationEntryPoint') for s in sup):
        return "security_component"
    if d.has('Entity'):
        return "entity"
    if d.has('Document'):
        return "document"
    if d.has('Embeddable'):
        return "embeddable"
    if d.has('MappedSuperclass'):
        return "mapped_superclass"
    if (d.kw == 'interface' and any(REPO_BASE.match(s) for s in sup)) or d.has('Repository'):
        return "repository"
    if any(re.search(r'(Exception|Error|Throwable)$', s) for s in sup):
        return "exception"
    if d.kw == 'enum' or (d.kw == 'class' and re.search(r'\benum\s+class\s+' + d.name, txt)):
        return "enum"
    if d.has('Service') or re.search(r'Service(Impl)?$', d.name):
        return "service"
    if d.has('Component', 'Configuration') or J.BEHAV.search(d.name):
        return "component"
    if d.kw in ('class', 'record', 'object'):
        return "dto"
    return "other"


# ---------------------------------------------------------------- fields (entities / DTOs / stores)

JAVA_FIELD = re.compile(r'^\s*((?:@[\w.]+(?:\s*\([^;]*?\))?\s*)*)((?:(?:public|protected|private|static|final|transient|volatile)\s+)*)([\w.]+(?:\s*<[^;=]*>)?(?:\s*\[\])*)\s+(\w+)\s*(?:=\s*(.*))?$', re.S)
KT_PROP = re.compile(r'^\s*((?:@[\w.:]+(?:\s*\([^)]*\))?\s*)*)((?:(?:private|protected|public|internal|override|open|lateinit|const)\s+)*)(val|var)\s+(\w+)\s*:\s*([^=]+?)\s*(?:=\s*(.*))?$', re.S)


def field_info(name, typ, anns, mods, init, line):
    a = {x["name"]: x["args"] for x in anns}
    rel = next((k for k in ('OneToMany', 'ManyToOne', 'OneToOne', 'ManyToMany') if k in a), None)
    info = {"name": name, "type": re.sub(r'\s+', '', typ), "line": line,
            "static": 'static' in mods or 'const' in mods, "final": 'final' in mods,
            "annotations": anns}
    if 'Id' in a:
        info["id"] = True
    if 'GeneratedValue' in a:
        info["generated"] = kv(a['GeneratedValue'], 'strategy') or True
    if 'Column' in a:
        col = a['Column']
        info["column"] = {k: kv(col, k) for k in ('name', 'unique', 'nullable', 'length') if kv(col, k) is not None}
    if 'JoinColumn' in a:
        jc = a['JoinColumn']
        info["join_column"] = {k: kv(jc, k) for k in ('name', 'referencedColumnName', 'nullable', 'unique') if kv(jc, k) is not None}
    for k in ('Embedded', 'EmbeddedId', 'Transient', 'Enumerated', 'ElementCollection', 'Version'):
        if k in a:
            info.setdefault("jpa", []).append(k)
    cons = {k: (a[k] or True) for k in ('NotNull', 'NotBlank', 'NotEmpty', 'Size', 'Min', 'Max', 'Email', 'Pattern', 'Positive', 'PositiveOrZero', 'Past', 'Future', 'Valid') if k in a}
    if cons:
        info["constraints"] = cons
    if rel:
        r = a[rel]
        tgt = re.findall(r'<\s*(\w+)\s*>', typ)
        info["relation"] = {"kind": rel, "target": (tgt[-1] if tgt else re.sub(r'[?\s]', '', typ)),
                            **{k: kv(r, k) for k in ('mappedBy', 'cascade', 'orphanRemoval', 'fetch', 'optional') if kv(r, k)}}
        cm = re.search(r'cascade\s*=\s*\{?([^}]*)\}?', r)
        if cm and 'cascade' in info["relation"]:
            info["relation"]["cascade"] = re.findall(r'CascadeType\.(\w+)', cm.group(1)) or info["relation"]["cascade"]
    if init is not None:
        info["init"] = re.sub(r'\s+', ' ', init.strip())[:120]
    return info


def enum_of(f: F, d: Decl) -> list[str]:
    """Constant names of a Java enum / Kotlin enum class (text up to the first top-level ';')."""
    if not d.ok:
        return []
    body = f.clean[d.body_start + 1:max(d.body_start + 1, d.body_end - 1)]
    depth, cut = 0, len(body)
    for i, ch in enumerate(body):
        if ch in '({[':
            depth += 1
        elif ch in ')}]':
            depth -= 1
        elif ch == ';' and depth == 0:
            cut = i
            break
    out = []
    for part in split_top(body[:cut]):
        part = re.sub(r'@\w+(\([^)]*\))?', '', part).strip()
        m = re.match(r'([A-Za-z_]\w*)', part)
        if m:
            out.append(m.group(1))
    return out


DATA_KINDS = ("entity", "document", "embeddable", "mapped_superclass", "dto")


def data_closure(nodes: dict, edges: set, ctx) -> list[str]:
    """Add the types that data classes are made of, at any depth: field types that are enums, embeddables,
    mapped superclasses or DTOs, and superclasses. Referenced *entities* are not added (P2 represents them
    as foreign-key ids). Returns the added files."""
    added, todo = [], sorted(nodes)
    while todo:
        rp = todo.pop()
        f = F.get(rp)
        d = Decl(f)
        if classify(f, d) not in DATA_KINDS:
            continue
        sup = {s for s, _ in d.supers}
        names = set(sup)
        for fl in fields_of(f, d):
            if not fl["static"]:
                names |= set(re.findall(r'[A-Za-z_]\w*', fl["type"]))
        for t in sorted(names):
            if t not in ctx[0]:
                continue
            c = J.pick(ctx[0][t], rp, f.imports)
            if not c or c == rp:
                continue
            ck = classify(F.get(c), Decl(F.get(c)))
            if ck in ("enum", "embeddable", "mapped_superclass", "dto") or (ck in ("entity", "document") and t in sup):
                edges.add((rp, c, "uses_type"))
                if c not in nodes:
                    nodes[c] = None
                    added.append(c)
                    todo.append(c)
    return sorted(added)


def fields_of(f: F, d: Decl) -> list[dict]:
    out = []
    if not d.ok:
        return out
    if f.kotlin:
        # primary constructor parameters
        m = re.search(r'\b(?:class)\s+' + d.name + r'\s*(?:<[^>]*>)?\s*(?:\w+\s+)*(?:constructor\s*)?\(', f.clean)
        if m:
            po = m.end() - 1
            pe = f.balanced(po, '(', ')')
            for p in split_top(f.nocomment[po + 1:pe - 1]):
                mm = KT_PROP.match(p)
                if mm:
                    out.append(field_info(mm.group(4), mm.group(5), ann_list(mm.group(1)), mm.group(2).split(),
                                          mm.group(6), f.line_of(po)))
        # body properties: lines that start at brace depth 1, with the annotation lines just above them
        t, d_ = f.clean, 0
        first, last = f.line_of(d.body_start), f.line_of(d.body_end)
        depth_at = {}
        off = sum(len(x) + 1 for x in f.cl[:first - 1])
        for i in range(first, last + 1):
            depth_at[i] = d_
            ln = f.cl[i - 1]
            for j, ch in enumerate(ln):
                if off + j < d.body_start:
                    continue
                d_ += (ch == '{') - (ch == '}')
            off += len(ln) + 1
        for i in range(first + 1, last + 1):
            if depth_at.get(i) != 1:
                continue
            mm = KT_PROP.match(f.nl[i - 1])
            if not mm:
                continue
            k, anns = i - 1, []
            while k > first and f.nl[k - 1].strip().startswith('@'):
                anns = ann_list(f.nl[k - 1]) + anns
                k -= 1
            out.append(field_info(mm.group(4), mm.group(5), anns + ann_list(mm.group(1)), mm.group(2).split(),
                                  mm.group(6), i))
        return out
    for s, e, cseg in d.members():
        if '(' in re.sub(r'@[\w.]+\s*\([^)]*\)', '', cseg).split('=')[0]:
            continue                                    # method / constructor / call
        seg = f.nocomment[s:e]
        mm = JAVA_FIELD.match(seg)
        if not mm or mm.group(3) in ('return', 'package', 'import'):
            continue
        line = f.line_of(s + len(seg) - len(seg.lstrip()))
        out.append(field_info(mm.group(4), mm.group(3), ann_list(mm.group(1)), mm.group(2).split(), mm.group(5), line))
    return out


COLLECTION = re.compile(r'^(?:java\.util\.)?(List|ArrayList|LinkedList|Map|HashMap|LinkedHashMap|TreeMap|ConcurrentHashMap|ConcurrentMap|Set|HashSet|LinkedHashSet|TreeSet|Collection|Queue|Deque|MutableList|MutableMap|MutableSet|CopyOnWriteArrayList)\b')
COUNTER = re.compile(r'^(?:java\.util\.concurrent\.atomic\.)?(AtomicLong|AtomicInteger)\b')


def stores_of(f: F, d: Decl, kind: str) -> list[dict]:
    """Mutable state kept in memory by a (singleton) bean: collections and id counters."""
    if kind not in ("service", "component", "repository", "controller", "other"):
        return []
    out = []
    for fl in fields_of(f, d):
        t = fl["type"]
        if not (COLLECTION.match(t) or COUNTER.match(t)):
            continue
        if not (fl["static"] or kind != "other") or fl.get("init") is None:
            continue
        out.append({"file": f.rp, "class": d.name, "name": fl["name"], "type": t, "static": fl["static"],
                    "role": "counter" if COUNTER.match(t) else "table", "line": fl["line"], "init": fl.get("init")})
    return out


# ---------------------------------------------------------------- repositories

DERIVED = re.compile(r'^(find|read|get|query|search|stream|count|exists|delete|remove)(?:First\d*|Top\d*|Distinct)*(All)?By(\w+?)(OrderBy\w+)?$')
OPS = r'(IsNot|Not|IgnoreCase|Containing|Contains|StartingWith|EndingWith|Like|NotLike|In|NotIn|IsNull|Null|IsNotNull|NotNull|True|False|Between|LessThanEqual|LessThan|GreaterThanEqual|GreaterThan|Before|After|Is|Equals)$'


def repository_of(f: F, d: Decl) -> dict:
    entity = id_type = None
    for s, g in d.supers:
        if REPO_BASE.match(s) and g:
            ps = split_top(g)
            if ps and entity is None:
                entity = ps[0]
                id_type = ps[1] if len(ps) > 1 else None
    methods = []
    for name, spans in sorted(f.methods().items()):
        for (s, e) in spans:
            head = '\n'.join(f.nl[s - 1:e])
            anns = ann_list(head.split(name + '(')[0] if name + '(' in head else head)
            q = next((a for a in anns if a["name"] == 'Query'), None)
            info = {"name": name, "line": s, "signature": re.sub(r'\s+', ' ', head.strip())[:300]}
            if q:
                vm = re.search(r'(?:value\s*=\s*)?"((?:[^"\\]|\\.)*)"', q["args"])
                info["query"] = {"value": vm.group(1) if vm else q["args"], "native": bool(re.search(r'nativeQuery\s*=\s*true', q["args"]))}
            dm = DERIVED.match(name)
            if dm and not q:
                props = [re.sub(OPS, '', p) or p for p in re.split(r'And|Or', dm.group(3))]
                info["derived"] = {"op": dm.group(1), "all": bool(dm.group(2)), "props": props,
                                   "connectives": re.findall(r'And|Or', dm.group(3)), "order_by": dm.group(4)}
            if any(a["name"] in ('Modifying', 'Transactional') for a in anns):
                info["modifying"] = True
            methods.append(info)
    return {"entity": entity, "id_type": id_type, "bases": [s for s, _ in d.supers if REPO_BASE.match(s)],
            "custom_methods": methods}


# ---------------------------------------------------------------- exceptions / handlers / security

def exception_of(f: F, d: Decl) -> dict:
    rs = d.ann('ResponseStatus')
    out = {"name": d.name, "extends": [s for s, _ in d.supers]}
    if rs:
        out["response_status"] = statuses(rs["args"]) or rs["args"]
    return out


def handlers_of(f: F, d: Decl) -> list[dict]:
    out = []
    if 'ExceptionMapper' in [s for s, _ in d.supers]:
        g = next((g for s, g in d.supers if s == 'ExceptionMapper'), '')
        out.append({"exceptions": [g.strip()] if g else [], "statuses": statuses(f.nocomment), "line": 1, "via": "ExceptionMapper"})
        return out
    for name, spans in f.methods().items():
        for (s, e) in spans:
            blk = '\n'.join(f.nl[s - 1:e])
            hm = re.search(r'@ExceptionHandler\s*(\(([^)]*)\))?', blk)
            if not hm:
                continue
            exs = re.findall(r'(\w+)(?:\.class|::class)', hm.group(2) or '')
            if not exs:                              # handled type taken from the parameter
                pm = re.search(name + r'\s*\(\s*(?:final\s+)?(\w+)', blk)
                exs = [pm.group(1)] if pm else []
            out.append({"method": name, "exceptions": exs, "statuses": statuses(blk), "line": s, "via": "ExceptionHandler"})
    return out


# ---------------------------------------------------------------- endpoints

def parse_params(params: str) -> list[dict]:
    out = []
    params = re.sub(r'/\*.*?\*/|//[^\n]*', ' ', params, flags=re.S)
    inner = params.strip()[1:-1] if params.strip().startswith('(') else params
    for p in split_top(inner):
        if not p:
            continue
        anns = ann_list(p)
        rest = re.sub(r'@[\w.]+(?:\s*\((?:[^()]|\([^()]*\))*\))?', ' ', p).replace('final ', ' ')
        rest = re.sub(r'\s+', ' ', rest).strip()           # multi-line generic types (Kotlin type-use annotations)
        rest = re.sub(r'\s*([<>,])\s*', r'\1', rest).rstrip(',').replace(',>', '>')
        km = re.match(r'(\w+)\s*:\s*(.+)$', rest)            # Kotlin  name: Type
        if km:
            name, typ = km.group(1), km.group(2)
        else:
            jm = re.match(r'(.+?)\s+(\w+)$', rest)            # Java    Type name
            typ, name = (jm.group(1), jm.group(2)) if jm else (rest, '')
        src = next((a["name"] for a in anns if a["name"] in (
            'PathVariable', 'RequestParam', 'RequestBody', 'RequestHeader', 'CookieValue', 'RequestPart', 'ModelAttribute',
            'MatrixVariable', 'PathParam', 'QueryParam', 'HeaderParam', 'FormParam', 'CookieParam', 'BeanParam', 'Context',
            'Auth', 'AuthenticationPrincipal', 'CurrentUser')), None)
        out.append({"name": name, "type": re.sub(r'\s+', '', typ), "source": src,
                    "annotations": [a["name"] for a in anns]})
    return out


MEDIA_CONST = {   # Spring org.springframework.http.MediaType / JAX-RS javax.ws.rs.core.MediaType
    "APPLICATION_JSON": "application/json", "APPLICATION_JSON_UTF8": "application/json",
    "APPLICATION_XML": "application/xml", "TEXT_XML": "text/xml", "TEXT_PLAIN": "text/plain", "TEXT_HTML": "text/html",
    "APPLICATION_FORM_URLENCODED": "application/x-www-form-urlencoded", "MULTIPART_FORM_DATA": "multipart/form-data",
    "APPLICATION_OCTET_STREAM": "application/octet-stream", "APPLICATION_PDF": "application/pdf",
    "APPLICATION_PROBLEM_JSON": "application/problem+json", "APPLICATION_JSON_PATCH_JSON": "application/json-patch+json",
    "APPLICATION_MERGE_PATCH_JSON": "application/merge-patch+json", "APPLICATION_NDJSON": "application/x-ndjson",
    "TEXT_EVENT_STREAM": "text/event-stream", "WILDCARD": "*/*", "ALL": "*/*"}


def media_types(text: str, attr: str, jaxrs: str, ctx, from_rp: str) -> tuple[list[str] | None, list[str]]:
    """Media types of `<attr> = ...` (Spring) or `@<jaxrs>(...)` (JAX-RS) in annotation text.
    Constants are resolved (framework tables, then `NAME = "..."` in the app). `None` = not declared;
    `[]` = declared as any (`*/*`). Second value: tokens that could not be resolved."""
    m = re.search(r'\b' + attr + r'\s*=\s*(\{[^}]*\}|"[^"]*"|[\w.]+)', text) or \
        re.search(r'@' + jaxrs + r'\s*\(\s*(\{[^}]*\}|"[^"]*"|[\w.]+)', text)
    if not m:
        return None, []
    out, unresolved = [], []
    for tok in re.findall(r'"([^"]*)"|([\w.]+)', m.group(1)):
        lit, const = tok
        if lit:
            out.append(lit)
            continue
        name = const.split(".")[-1]
        base = re.sub(r'_VALUE$', '', name)
        if base in MEDIA_CONST:
            out.append(MEDIA_CONST[base])
            continue
        owner = const.split(".")[-2] if "." in const else None
        val = None
        for rp in (ctx[0].get(owner, []) if owner else []) + [from_rp]:
            vm = re.search(r'\b' + re.escape(name) + r'\s*=\s*"([^"]+)"', F.get(rp).nocomment)
            if vm:
                val = vm.group(1)
                break
        if val:
            out.append(val)
        else:
            unresolved.append(const)
    out = sorted({re.split(r'\s*;', v)[0].strip().lower() for v in out})
    return ([] if "*/*" in out else out), unresolved


def mappings_of(rp: str) -> list[dict]:
    """HTTP mappings of a controller file (scan_sources), minus those inside comments:
    scan_sources reads raw text, so a commented-out handler would otherwise count as an endpoint."""
    path = os.path.join(F.base, rp)
    f = F.get(rp)
    live = []
    for mp in scan_sources.parse_file(path, rp):
        ln = f.cl[mp["line"] - 1] if mp["line"] - 1 < len(f.cl) else ''
        if '@' in ln:
            live.append(mp)
    return live


def load_endpoint_rows(app: str) -> list[dict]:
    with open(DS / "endpoints.csv", encoding="utf-8-sig") as fh:
        return [r for r in csv.DictReader(fh) if r["app"] == app]


# ---------------------------------------------------------------- graph

def topo_units(nodes: dict, edges: set) -> list[dict]:
    """Merge strongly connected components, then order so that dependencies come first.
    Ties are broken by node kind (entity < repository < service < controller) then path."""
    adj = C.defaultdict(set)
    for a, b, _ in edges:
        if a in nodes and b in nodes and a != b:
            adj[a].add(b)
    index, low, on, stack, comps, n = {}, {}, set(), [], [], [0]

    def strong(v):                                   # iterative Tarjan
        work = [(v, iter(sorted(adj[v])))]
        index[v] = low[v] = n[0]
        n[0] += 1
        stack.append(v)
        on.add(v)
        while work:
            u, it = work[-1]
            w = next(it, None)
            if w is not None:
                if w not in index:
                    index[w] = low[w] = n[0]
                    n[0] += 1
                    stack.append(w)
                    on.add(w)
                    work.append((w, iter(sorted(adj[w]))))
                elif w in on:
                    low[u] = min(low[u], index[w])
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[u])
            if low[u] == index[u]:
                comp = []
                while True:
                    w = stack.pop()
                    on.discard(w)
                    comp.append(w)
                    if w == u:
                        break
                comps.append(sorted(comp))

    for v in sorted(nodes):
        if v not in index:
            strong(v)
    cid = {v: i for i, c in enumerate(comps) for v in c}
    deps = C.defaultdict(set)
    for a in adj:
        for b in adj[a]:
            if cid[a] != cid[b]:
                deps[cid[a]].add(cid[b])
    users = C.defaultdict(set)
    for a, bs in deps.items():
        for b in bs:
            users[b].add(a)
    key = lambda i: (min(KIND_RANK[nodes[v]["kind"]] for v in comps[i]), comps[i][0])
    remaining = {i: len(deps[i]) for i in range(len(comps))}
    heap = [(key(i), i) for i, k in remaining.items() if k == 0]
    heapq.heapify(heap)
    order, uid = [], {}
    while heap:
        _, i = heapq.heappop(heap)
        uid[i] = f"u{len(order) + 1:02d}"
        order.append(i)
        for j in users[i]:
            remaining[j] -= 1
            if remaining[j] == 0:
                heapq.heappush(heap, (key(j), j))
    units = []
    for i in order:
        kinds = sorted({nodes[v]["kind"] for v in comps[i]}, key=KIND_RANK.get)
        stages = sorted({STAGE[k] for k in kinds})
        units.append({"id": uid[i], "files": comps[i], "kinds": kinds, "stage": stages[0] if len(stages) == 1 else stages,
                      "cycle": len(comps[i]) > 1, "depends_on": sorted(uid[j] for j in deps[i])})
    return units


# ---------------------------------------------------------------- state access (read / write)

ATOMIC_WRITE = {'incrementAndGet', 'getAndIncrement', 'decrementAndGet', 'getAndDecrement', 'addAndGet', 'getAndAdd',
                'getAndSet', 'compareAndSet', 'lazySet', 'updateAndGet', 'getAndUpdate', 'accumulateAndGet'}
WRITE_OP = re.compile(r'^(save|insert|update|delete|remove|persist|merge|flush|create|add|put|set|clear|replace|compute'
                      r'|increment|decrement|retain|push|pop|poll|offer|sort|truncate|drop|upsert)')
READ_OP = re.compile(r'^(find|get|read|query|search|stream|count|exists|load|fetch|select|list|is|contains|size|values'
                     r'|keySet|entrySet|iterator|forEach|filter|indexOf|toList|toArray|peek|first|last|any|all|none|map'
                     r'|copy|sorted|equals|hashCode|toString)')
CALL_RX = re.compile(r'\b(\w+)\s*(?:\?\.|!!\.|\.)\s*(\w+)\s*\(')


def op_mode(name: str) -> str:
    """read / write / unknown for a method called on a repository or an in-memory collection, by name."""
    if name in ATOMIC_WRITE or WRITE_OP.match(name):
        return "write"
    if READ_OP.match(name):
        return "read"
    return "unknown"


def repo_call_mode(name: str, repo: dict) -> str:
    m = next((x for x in repo["custom_methods"] if x["name"] == name), None)
    if m and m.get("query"):
        q = m["query"]["value"].strip().lower()
        if m.get("modifying") or re.match(r'(delete|update|insert)\b', q):
            return "write"
        if re.match(r'(select|from)\b', q) or q.startswith('{'):
            return "read"
    if m and m.get("derived"):
        return "write" if m["derived"]["op"] in ("delete", "remove") else "read"
    return op_mode(name)            # inherited CRUD (findById, save, deleteById, ...) or unknown custom


def merge_modes(modes) -> str:
    s = set(modes) - {"unknown"}
    if s == {"read", "write"}:
        return "read_write"
    return s.pop() if s else "unknown"


def regions(sl, rp: str) -> list[tuple[int, int]]:
    """Line ranges of `rp` that belong to the slice (whole file for type-level inclusions)."""
    f = F.get(rp)
    spans = sl.meths.get(rp) or set()
    return [(1, len(f.lines))] if rp in sl.whole or not spans else sorted(spans)


def state_access(sl, nodes: dict, repos: dict, stores: list, index) -> tuple[list, dict]:
    """What state one endpoint's slice touches: repository calls and in-memory store operations.
    Returns (per-target list, {(from_file, repo_file): {method: mode}})."""
    repo_by_type = {k: v for k, v in repos.items()}
    repo_file = {v["file"]: k for k, v in repos.items()}
    calls = C.defaultdict(lambda: C.defaultdict(set))       # repo type -> method -> {caller file}
    store_ops = C.defaultdict(dict)                          # "Class.NAME" -> {op: mode}
    edge_acc = C.defaultdict(dict)
    for rp in sl.meths:
        if nodes.get(rp, {}).get("kind") in ("entity", "document", "embeddable", "dto", "exception", "enum") or rp in repo_file:
            continue
        f = F.get(rp)
        for s, e in regions(sl, rp):
            txt = '\n'.join(f.cl[s - 1:e])
            for m in CALL_RX.finditer(txt):
                recv, meth = m.group(1), m.group(2)
                if recv == 'this':
                    continue
                t = recv if recv in repo_by_type else J.decl_type(f, recv, index)
                if t in repo_by_type:
                    calls[t][meth].add(rp)
                    edge_acc[(rp, repo_by_type[t]["file"])][meth] = repo_call_mode(meth, repo_by_type[t])
            for st in stores:
                if st["file"] != rp:
                    continue
                key = f'{st["class"]}.{st["name"]}'
                for m in re.finditer(r'\b' + re.escape(st["name"]) + r'\b(\s*\.\s*(\w+)\s*\()?', txt):
                    if m.group(2):
                        store_ops[key][m.group(2)] = op_mode(m.group(2))
                    elif not re.match(r'\s*=(?!=)', txt[m.end():]) and not re.search(r'(List|Map|Set|Long|Integer)\S*\s*$', txt[:m.start()]):
                        store_ops[key]["<alias>"] = "read"      # collection returned or passed on as a whole
    out = []
    for t in sorted(calls):
        ms = {k: repo_call_mode(k, repo_by_type[t]) for k in sorted(calls[t])}
        out.append({"target": t, "kind": "repository", "entity": repo_by_type[t]["entity"], "methods": ms,
                    "mode": merge_modes(ms.values()),
                    **({"unknown": [k for k, v in ms.items() if v == "unknown"]} if "unknown" in ms.values() else {})})
    for key in sorted(store_ops):
        ops = dict(sorted(store_ops[key].items()))
        out.append({"target": key, "kind": "store", "ops": ops, "mode": merge_modes(ops.values()),
                    **({"unknown": [k for k, v in ops.items() if v == "unknown"]} if "unknown" in ops.values() else {})})
    return out, edge_acc


def same_method(x, y) -> bool:
    """Self-edge, or the handler root span vs the same method's span as found by F.methods()
    (they differ only by where the annotation block starts)."""
    return x == y or (x[0] == y[0] and x[2] == y[2] and x[1] is not None and y[1] is not None)


def method_ref(rp: str, s: int, e: int, root_names: dict) -> dict:
    name = root_names.get((rp, s, e))
    if name is None:
        name = next((nm for nm, spans in F.get(rp).methods().items() if (s, e) in spans), None)
    return {"file": rp, "method": name, "lines": [s, e]}


# ---------------------------------------------------------------- main

def repo_rel(p: str) -> str:
    """Path relative to the repo when inside it, else '<external>/<name>' (no absolute local paths in output)."""
    try:
        return Path(p).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return "<external>/" + Path(p).parent.name + "/" + Path(p).name


def build(args) -> dict:
    warnings, csv_rows = [], []
    if args.module:
        app, controller = args.module.split(':', 1)
        apps = {a["app"]: a for a in json.load(open(DS / "archive_full" / "_apps.json", encoding="utf-8"))}
        sdir = apps[app]["source_dir"]
        if args.emb:
            F.base = os.path.abspath(args.emb)
            source_mode = "emb"
        else:
            F.base = str(DS / "raw_slices" / app)
            source_mode = "raw_slices"
            warnings.append("source = dataset_selection/raw_slices (only sliced files): exception handlers / "
                            "security config outside the slices are not visible; use --emb for the full app")
        index_root = os.path.join(F.base, sdir)
        csv_rows = [r for r in load_endpoint_rows(app)
                    if re.search(r'controller \S*/' + re.escape(controller) + r'\.(java|kt):', r["source_files"])]
        if not csv_rows:
            sys.exit(f"no endpoints for {args.module} in dataset_selection/endpoints.csv")
        sample_id = f"{app}-{controller}"
        ctrl_rp = re.search(r'controller (\S+):\d+-\d+', csv_rows[0]["source_files"]).group(1)
    else:
        raw_root = Path(getattr(args, "raw_root", None) or ROOT / "raw")
        F.base = str(raw_root / args.raw / "source")
        index_root, source_mode, app = F.base, "raw", args.raw
        sample_id = args.raw
        ctrl_rp = None
        man_p = raw_root / args.raw / "manifest.json"
        manifest = json.load(open(man_p, encoding="utf-8")) if man_p.exists() else None
        if manifest:                      # sample packaged by P0: endpoints + selection metadata come from it
            app = manifest["app"]
            for e in manifest["endpoints"]:
                row = dict(e["selection"])
                row["source_files"] = re.sub(r'controller \S+:', f'controller {e["handler"]["file"][len("source/"):]}:',
                                             row.get("source_files", ""), count=1)
                csv_rows.append(row)
            source_mode = "raw+manifest"
    F.cache.clear()
    ctx = J.build_index(index_root, include_enums=True)
    all_files = sorted({rp for rps in ctx[0].values() for rp in rps})

    # endpoints: (rp, start, end, mapping, csv row)
    endpoints = []
    if csv_rows and ctrl_rp is None:
        ctrl_rp = re.search(r'controller (\S+):\d+-\d+', csv_rows[0]["source_files"]).group(1)
    if csv_rows:
        maps = mappings_of(ctrl_rp)
        for r in csv_rows:
            m = re.search(r'controller (\S+):(\d+)-(\d+)', r["source_files"])
            hs, he = int(m.group(2)), int(m.group(3))
            mp = next((x for x in maps if x["method"] == r["handler"] and x["line"] <= he and x["end_line"] >= hs), None) \
                or next((x for x in maps if x["line"] <= he and x["end_line"] >= hs), None)
            endpoints.append((m.group(1), hs, he, mp, r))
    else:
        for rp in all_files:
            for mp in mappings_of(rp):
                cname = os.path.splitext(os.path.basename(rp))[0]
                if args.controller and cname != args.controller:
                    continue
                endpoints.append((rp, mp["line"], mp["end_line"], mp, None))
        if not endpoints:
            sys.exit("no HTTP mappings found")
        ctrl_rp = endpoints[0][0]

    nodes, edges, ep_out, oracles = {}, set(), [], {}
    slices, mcalls, root_names, node_spans = [], set(), {}, C.defaultdict(set)
    for rp, hs, he, mp, row in endpoints:
        hf = F.get(rp)
        sl = J.Slice(ctx, rp, hf._ann_start(hs), he, lower_types=True, skip_signature=True)
        root_names[sl.root] = (mp or {}).get("method") or (row or {}).get("handler")
        sec_notes = []
        if row and row["auth_location"].startswith("framework_config"):
            sec = re.search(r'security (\S+?\.(?:java|kt))', row["source_files"]) or \
                re.search(r'(\w+\.(?:java|kt))[: ]', row["auth_evidence"])
            if sec and J.attach_security_config(sl, ctx, os.path.basename(sec.group(1)), rp):
                sec_notes.append("security config attached: " + os.path.basename(sec.group(1)))
            else:
                warnings.append(f"{row['method']} {row['path']}: auth in framework config but config file not found in source")
        for x in list(sl.whole):
            sl.meths.setdefault(x, set())
        edges |= sl.edges
        mcalls |= sl.mcalls
        for f_rp in sl.meths:
            nodes.setdefault(f_rp, None)
            if f_rp not in sl.whole:
                node_spans[f_rp] |= sl.meths[f_rp]
        raw_t, cln_t = J.slice_text(sl)
        ep = {"id": f"{(mp or {}).get('verb') or (row or {}).get('method')} {(row or {}).get('path') or (mp or {}).get('path')}",
              "handler": {"file": rp, "method": (mp or {}).get("method") or (row or {}).get("handler"), "lines": [hs, he]},
              "slice": {"files": J.fmt_ranges(sl), "loc": sl.loc(), "capped": sl.capped},
              "hard_reasons": J.detect_hard(raw_t, cln_t)}
        if mp:
            consumes, unres = media_types(mp["annotations"], "consumes", "Consumes", ctx, rp)
            if consumes is None:                                  # class-level @RequestMapping / @Consumes
                consumes, unres = media_types(mp.get("cls_ann", ""), "consumes", "Consumes", ctx, rp)
            produces, unres_p = media_types(mp["annotations"], "produces", "Produces", ctx, rp)
            if produces is None:
                produces, unres_p = media_types(mp.get("cls_ann", ""), "produces", "Produces", ctx, rp)
            for u in unres + unres_p:
                warnings.append(f"{mp['verb']} {mp['path']}: media type constant {u} not resolved")
            ep["mapping"] = {"verb": mp["verb"], "path": mp["path"], "params": parse_params(mp["params"]),
                             "consumes": consumes or [], "produces": produces or [],
                             "annotations": [a["name"] + (f'({a["args"]})' if a["name"] in ('PreAuthorize', 'Secured', 'RolesAllowed', 'ResponseStatus') else '')
                                             for a in ann_list(mp["annotations"]) if a["name"] not in ('Operation', 'ApiOperation', 'ApiResponses', 'ApiResponse')]}
        if row:
            ep["selection"] = {k: row[k] for k in ("requires_auth", "auth_location", "auth_evidence", "state_changing",
                                                   "has_constraints", "constraints", "ownership_check", "operation_id",
                                                   "has_tests", "test_files", "ghi_chu")}
        if sec_notes:
            ep["notes"] = sec_notes
        ep_out.append(ep)
        slices.append((ep, sl, row))
        # oracles inside this slice (method ranges + whole files)
        for f_rp, spans in sl.meths.items():
            f = F.get(f_rp)
            rng = [(1, len(f.lines))] if f_rp in sl.whole or not spans else sorted(spans)
            for s, e in rng:
                for i in range(s, min(e, len(f.cl)) + 1):
                    ln = f.cl[i - 1]
                    for kind, rx in (("time", J.TIME_RX), ("random", J.RAND_RX), ("uuid", J.UUID_RX)):
                        if rx.search(ln):
                            o = oracles.setdefault((f_rp, i, kind), {"kind": kind, "file": f_rp, "line": i,
                                                                     "text": f.nl[i - 1].strip()[:120], "endpoints": []})
                            if ep["id"] not in o["endpoints"]:
                                o["endpoints"].append(ep["id"])

    # data types the data classes are built from (enums, embeddables, superclasses, nested DTOs), any depth
    closure_added = data_closure(nodes, edges, ctx)

    # classify nodes
    entities, repos, stores, exceptions, enums = {}, {}, [], {}, {}
    for rp in sorted(nodes):
        f = F.get(rp)
        d = Decl(f)
        kind = classify(f, d)
        nodes[rp] = {"kind": kind, "type": d.name if d.ok else None, "stage": STAGE[kind]}
        if rp in closure_added:
            nodes[rp]["added_by"] = "data_closure"
        if kind in DATA_KINDS:
            entities[d.name] = {"file": rp, "kind": kind, "fields": [x for x in fields_of(f, d) if not x["static"]],
                                "table": kv((d.ann('Table') or d.ann('Document') or {"args": ""})["args"], 'name')
                                or (d.ann('Document') or {}).get("args", "").strip('"') or None,
                                "extends": [s for s, _ in d.supers],
                                "generic": bool(re.search(r'\b' + re.escape(d.name) + r'\s*<', f.clean)),
                                "class_annotations": [a["name"] for a in d.annotations]}
        elif kind == "enum":
            enums[d.name] = {"file": rp, "constants": enum_of(f, d)}
        elif kind == "repository":
            repos[d.name] = {"file": rp, **repository_of(f, d)}
        elif kind == "exception":
            exceptions[d.name] = {"file": rp, **exception_of(f, d)}
        stores += stores_of(f, d, kind)
        if rp in node_spans:
            nodes[rp]["methods_in_slice"] = [method_ref(rp, s, e, root_names) for s, e in sorted(node_spans[rp])]
        else:
            nodes[rp]["whole_file"] = True

    # read / write access to state (repositories, in-memory stores), per endpoint and per edge
    edge_access = C.defaultdict(dict)
    for ep, sl, row in slices:
        acc, eacc = state_access(sl, nodes, repos, stores, ctx[0])
        ep["state_access"] = acc
        ep["writes_state"] = any(a["mode"] in ("write", "read_write") for a in acc)
        for k, v in eacc.items():
            edge_access[k].update(v)
        unknown = [f'{a["target"]}.{u}' for a in acc for u in a.get("unknown", [])]
        if unknown:
            warnings.append(f"{ep['id']}: read/write mode unknown for {', '.join(unknown)}")
        if row and row["state_changing"] in ("yes", "no") and (row["state_changing"] == "yes") != ep["writes_state"]:
            warnings.append(f"{ep['id']}: endpoints.csv state_changing={row['state_changing']} but facts writes_state="
                            f"{ep['writes_state']} (check cascade / framework writes / heuristics)")

    # app-wide context: exception handlers, @ResponseStatus exceptions, security configs (not only in slice)
    exc_handlers, sec_configs = [], []
    for rp in all_files:
        f = F.get(rp)
        if not re.search(r'@(Rest)?ControllerAdvice|ExceptionMapper|@ResponseStatus|EnableWebSecurity|SecurityFilterChain|WebSecurityConfigurerAdapter', f.clean):
            continue
        d = Decl(f)
        k = classify(f, d)
        if k == "exception_handler":
            exc_handlers.append({"file": rp, "class": d.name, "handlers": handlers_of(f, d)})
        elif k == "security_config":
            sec_configs.append({"file": rp, "class": d.name, "in_slice": rp in nodes})
        elif k == "exception" and d.name not in exceptions:
            exceptions[d.name] = {"file": rp, **exception_of(f, d), "in_slice": False}
    if not exc_handlers:
        warnings.append("no @ControllerAdvice / ExceptionMapper found in source: exception -> status mapping must come "
                        "from @ResponseStatus, framework defaults or P3 (record as ASSUMPTION)")
    if any(n["kind"] == "controller" for n in nodes.values()) and not entities and not stores:
        warnings.append("no entity and no in-memory store found in slice: State shape must be decided in P2/P3")

    units = topo_units(nodes, edges)
    return {
        "facts_version": FACTS_VERSION,
        "sample_id": sample_id,
        "app": app,
        "controller_file": ctrl_rp,
        "source": {"mode": source_mode, "base": repo_rel(F.base) if source_mode != "emb" else "<EMB>",
                   "index_root": os.path.relpath(index_root, F.base).replace(chr(92), '/')},
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "endpoints": ep_out,
        "nodes": [{"file": rp, **v} for rp, v in sorted(nodes.items())],
        "edges": [{"from": a, "to": b, "kind": k,
                   **({"access": {"methods": dict(sorted(edge_access[(a, b)].items())),
                                  "mode": merge_modes(edge_access[(a, b)].values())}} if (a, b) in edge_access and k == "calls" else {})}
                  for a, b, k in sorted(edges) if a in nodes and b in nodes],
        "method_edges": sorted(({"from": method_ref(*x, root_names), "to": method_ref(*y, root_names)}
                                for x, y in mcalls if x[0] in nodes and y[0] in nodes and not same_method(x, y)),
                               key=lambda d: (d["from"]["file"], d["from"]["lines"], d["to"]["file"], d["to"]["lines"])),
        "units": units,
        "entities": entities,
        "enums": enums,
        "repositories": repos,
        "in_memory_stores": stores,
        "exceptions": exceptions,
        "exception_handlers": exc_handlers,
        "security_configs": sec_configs,
        "oracles": sorted(oracles.values(), key=lambda o: (o["file"], o["line"])),
        "slicer": {"module": "pipeline/scripts/jslice.py", "lower_types": True, "skip_signature": True, "stop_at": J.STOP_AT,
                   "depth_types": J.DEPTH_TYPES},
        "warnings": warnings,
    }


def main() -> None:
    # The slicer iterates over sets of strings, so capped slices depend on hash randomisation.
    # Re-run under a fixed seed to make facts.json reproducible.
    if os.environ.get("PYTHONHASHSEED") != "0":
        import subprocess
        env = {**os.environ, "PYTHONHASHSEED": "0"}
        sys.exit(subprocess.run([sys.executable, "-X", "utf8", *sys.argv], env=env).returncode)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--module", help="<app>:<ControllerClass> from dataset_selection/modules.csv")
    g.add_argument("--raw", help="<api_id> under raw/ (uses raw/<api_id>/source)")
    ap.add_argument("--controller", help="with --raw: keep only this controller class")
    ap.add_argument("--emb", help="with --module: EMB checkout, to read the full app instead of raw_slices")
    ap.add_argument("--out", help="output file (default: raw/<api_id>/facts.json or pipeline/out/<sample>/facts.json)")
    args = ap.parse_args()
    facts = build(args)
    if args.out:
        out = Path(args.out)
    elif args.raw:
        out = ROOT / "raw" / args.raw / "facts.json"
    else:
        out = ROOT / "pipeline" / "out" / facts["sample_id"] / "facts.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(facts, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{facts['sample_id']}: {len(facts['endpoints'])} endpoints, {len(facts['nodes'])} files, "
          f"{len(facts['units'])} units, {len(facts['entities'])} data types, {len(facts['repositories'])} repositories, "
          f"{len(facts['in_memory_stores'])} stores, {len(facts['warnings'])} warnings -> {out}")


if __name__ == "__main__":
    main()
