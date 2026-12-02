"""Static slicer for Java/Kotlin web apps (Spring / JAX-RS). Regex-based: no build, no execution.

Extracted from dataset_selection/scripts/tier2b.py so that dataset selection (tier 2b) and the
phase-1 pipeline (P1, pipeline/scripts/facts.py) share one slicer. Traversal is unchanged from
tier2b; the only addition is that `Slice` records the dependency edges it follows:
  * `edges`  : {(from_file, to_file, kind)}, kind in {"calls", "uses_type", "secured_by"}
  * `mcalls` : {((rp, s, e), (rp2, s2, e2))} method-level call edges

Paths (`rp`) are relative to `F.base`, which the caller must set before use.
"""
import os
import re
import collections as C

STOP_AT = 5000          # stop expanding a slice beyond this many lines (value is then a lower bound)
DEPTH_TYPES = 2         # how far referenced data types are followed

TOK = re.compile(r'//[^\n]*|/\*.*?\*/|"""(?:.|\n)*?"""|"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'', re.S)


def lp(p):
    """Long-path-safe absolute path on Windows."""
    a = os.path.abspath(p)
    return (chr(92) * 2 + '?' + chr(92) + a) if os.name == 'nt' else a


def blank(s):
    return re.sub(r'[^\n]', ' ', s)


# ---------------------------------------------------------------- per-file analysis
class F:
    """One source file. `clean` blanks comments and string literals, `nocomment` blanks only comments;
    both keep the exact length and line layout of `raw`, so offsets and line numbers agree."""
    base = None
    cache = {}

    def __init__(self, rp):
        self.rp = rp
        raw = open(lp(os.path.join(F.base, rp)), encoding='utf-8', errors='replace').read()
        self.raw = raw
        self.lines = raw.split('\n')

        def cl(m):
            return blank(m.group(0))

        def nc(m):
            t = m.group(0)
            return blank(t) if t.startswith(('//', '/*')) else t
        self.clean = TOK.sub(cl, raw)
        self.nocomment = TOK.sub(nc, raw)
        self.cl = self.clean.split('\n')
        self.nl = self.nocomment.split('\n')
        self.code = [bool(x.strip()) for x in self.nl]
        self._methods = None
        self.kotlin = rp.endswith('.kt')
        self.imports = set(re.findall(r'^\s*import\s+([\w.]+)', raw, re.M))

    @staticmethod
    def get(rp):
        if rp not in F.cache:
            F.cache[rp] = F(rp)
        return F.cache[rp]

    def line_of(self, off):
        return self.clean.count('\n', 0, off) + 1

    def balanced(self, i, o, c):
        t = self.clean
        d = 0
        j = i
        n = len(t)
        while j < n:
            ch = t[j]
            if ch == o:
                d += 1
            elif ch == c:
                d -= 1
                if d == 0:
                    return j + 1
            j += 1
        return n

    def methods(self):
        """{name: [(start_line, end_line)]}"""
        if self._methods is not None:
            return self._methods
        t = self.clean
        out = C.defaultdict(list)
        KW = {'if', 'for', 'while', 'switch', 'catch', 'synchronized', 'return', 'new', 'throw', 'else', 'super', 'this', 'when', 'try', 'assert', 'do', 'fun', 'constructor', 'init'}
        if self.kotlin:
            rx = re.compile(r'\bfun\s+(?:<[^>]*>\s*)?(?:[\w.<>?]+\.)?(\w+)\s*\(')
            for m in rx.finditer(t):
                po = m.end() - 1
                pe = self.balanced(po, '(', ')')
                rest = t[pe:pe + 400]
                mm = re.match(r'\s*(?::\s*[^={;]+?)?\s*([{=])', rest)
                if not mm:
                    continue
                s = self.line_of(m.start())
                if mm.group(1) == '{':
                    e = self.line_of(self.balanced(pe + mm.end() - 1, '{', '}') - 1)
                else:
                    e = s
                    ind = len(self.lines[s - 1]) - len(self.lines[s - 1].lstrip())
                    k = s
                    while k < len(self.lines):
                        ln = self.cl[k]
                        if ln.strip() and (len(ln) - len(ln.lstrip())) <= ind and not ln.strip().startswith(('.', ')', '?', ':', '&&', '||')):
                            break
                        k += 1
                    e = k
                out[m.group(1)].append((self._ann_start(s), e))
        else:
            rx = re.compile(r'\b(\w+)\s*\(')
            for m in rx.finditer(t):
                nm = m.group(1)
                if nm in KW:
                    continue
                pre = t[max(0, m.start() - 60):m.start()].rstrip()
                if not pre or not re.search(r'[\w>\]]$', pre):
                    continue
                pw = re.search(r'(\w+)$', pre)
                if pw and pw.group(1) in ('return', 'new', 'throw', 'else', 'case', 'instanceof', 'yield', 'assert'):
                    continue
                po = m.end() - 1
                pe = self.balanced(po, '(', ')')
                rest = t[pe:pe + 300]
                mm = re.match(r'\s*(?:throws\s+[\w.,\s<>]+?)?\s*([{;])', rest)
                if not mm:
                    continue
                s = self.line_of(m.start())
                if mm.group(1) == '{':
                    e = self.line_of(self.balanced(pe + mm.end() - 1, '{', '}') - 1)
                else:
                    e = self.line_of(pe + mm.end() - 1)
                out[nm].append((self._ann_start(s), e))
        self._methods = out
        return out

    def _ann_start(self, s):
        k = s
        while k > 1 and self.lines[k - 2].strip().startswith('@'):
            k -= 1
        return k

    def locs(self, s, e):
        return [i for i in range(s, min(e, len(self.code)) + 1) if self.code[i - 1]]


# ---------------------------------------------------------------- type index of an app
TYPE_DECL = re.compile(r'(?m)^[ \t]*(?:@\w+(?:\([^)]*\))?\s*)*(?:(?:public|protected|private|abstract|final|static|sealed|open|data|enum|internal|inline|value|annotation)\s+)*(class|interface|object|record)\s+(\w+)([^{=;]*)')


SUPER_KW = {'extends', 'implements', 'permits', 'where', 'out', 'in', 'by', 'val', 'var', 'private', 'protected',
            'public', 'internal', 'constructor', 'final', 'override'}


TYPE_DECL_ENUM = re.compile(r'(?m)^[ \t]*(?:@\w+(?:\([^)]*\))?\s*)*(?:(?:public|protected|private|abstract|final|static|sealed|open|data|enum|internal|inline|value|annotation)\s+)*(class|interface|object|record|enum)\s+(\w+)([^{=;]*)')


def build_index(root, include_enums=False):
    """Index every non-test .java/.kt under `root`: (types: simple name -> [rp], impls: super -> [(cls, rp)]).
    `include_enums=True` also indexes Java `enum X` declarations (Kotlin `enum class` is always indexed).
    Off by default so that tier 2b output is unchanged."""
    decl = TYPE_DECL_ENUM if include_enums else TYPE_DECL
    rel = lambda p: os.path.relpath(p, F.base).replace(chr(92), '/')
    types = C.defaultdict(list)
    impls = C.defaultdict(list)
    for dp, dn, fn in os.walk(root):
        d = dp.replace(chr(92), '/')
        if re.search(r'/(test|tests|target|build|node_modules|\.git)(/|$)', d) or '/src/test' in d:
            continue
        for f in fn:
            if not f.endswith(('.java', '.kt')):
                continue
            p = os.path.join(dp, f)
            rp = rel(p)
            try:
                raw = open(lp(p), encoding='utf-8', errors='replace').read()
            except Exception:
                continue
            for m in decl.finditer(raw):
                nm = m.group(2)
                types[nm].append(rp)
                # Lower-case supertypes (e.g. `implements subProblemService`) are indexed too; they are only
                # looked up by Slice(lower_types=True), so the default traversal is unaffected.
                for sup in re.findall(r'\b([A-Za-z_]\w*)', m.group(3)):
                    if sup != nm and sup not in SUPER_KW:
                        impls[sup].append((nm, rp))
    return types, impls


def pick(cands, from_rp, imports):
    if not cands:
        return None
    if len(cands) == 1:
        return cands[0]
    for c in cands:
        stem = c.rsplit('.', 1)[0]
        for imp in imports:
            if stem.endswith(imp.replace('.', '/')):
                return c
    best = max(cands, key=lambda c: len(os.path.commonprefix([c, from_rp])))
    return best


BEHAV = re.compile(r'(Service|Controller|Resource|Manager|Handler|Facade|Impl|Client|Provider|Factory|Util|Utils|Helper|Mapper|Validator|Config|Configuration|Application|Test)$')
CALLKW = {'if', 'for', 'while', 'switch', 'catch', 'synchronized', 'return', 'new', 'throw', 'else', 'super', 'this', 'when', 'try', 'assert', 'do', 'fun', 'listOf', 'mapOf', 'setOf', 'println', 'require', 'check', 'also', 'let', 'apply', 'run', 'with', 'use'}

# ---------------------------------------------------------------- "hard to translate" signals
HARD = [
    ('SQL/ORM phức tạp (join/subquery/aggregate/native)', re.compile(r'(?is)(select\b[^;"]{0,400}?\bjoin\b)|(\(\s*select\b)|(\bgroup\s+by\b)|(\bhaving\b)|(nativeQuery\s*=\s*true)|(createNativeQuery)|(JdbcTemplate)|(CriteriaBuilder)|(\bSpecification<)|(JPAQuery|QueryDsl|DSLContext)|(Aggregation\.)|(\$group|\$lookup)|(\bMongoTemplate\b)|(\bEntityManager\b)|(\bcreateQuery\()|(@NamedQuery)|(\bsum\(|\bavg\()|(select\s+count\()')),
    ('gọi HTTP/RPC sang dịch vụ khác', re.compile(r'RestTemplate|WebClient|@FeignClient|FeignClient|HttpClient|OkHttp|HttpURLConnection|openConnection\(|ClientBuilder\.newClient|ws\.rs\.client|ManagedChannel|HttpRequest\.newBuilder|RestClient\b|Unirest|Retrofit')),
    ('Redis/Elasticsearch/MQ/cache phân tán', re.compile(r'Redis|Jedis|Lettuce|Elasticsearch|Kafka|RabbitTemplate|@RabbitListener|JmsTemplate|ActiveMQ|Hazelcast|@Cacheable|@CacheEvict|@CachePut|CacheManager|SqsClient|SnsClient')),
    ('file/email/ảnh/tài liệu', re.compile(r'new\s+File\(|java\.io\.File\b|\bFiles\.|\bPaths\.|FileInputStream|FileOutputStream|FileReader|FileWriter|MultipartFile|JavaMailSender|MimeMessage|SimpleMailMessage|ImageIO|BufferedImage|XSSFWorkbook|HSSFWorkbook|PDDocument|ZipInputStream|ZipOutputStream|ProcessBuilder|Runtime\.getRuntime|\bFile\(')),
    ('Java/Kotlin: @Async/@Scheduled/reflection/AOP/coroutine/reactive', re.compile(r'@Async\b|@Scheduled\b|CompletableFuture|java\.lang\.reflect|Class\.forName|getDeclaredMethod|getDeclaredField|\.getMethod\(|Proxy\.newProxyInstance|MethodHandle|kotlin\.reflect|@Aspect|@Around\b|ProceedingJoinPoint|suspend\s+fun|runBlocking|coroutineScope|\bMono<|\bFlux<|\bMono\.|\bFlux\.')),
]
TIME_RX = re.compile(r'(now\(\)|currentTimeMillis\(\)|new\s+Date\(\)|Instant\.now|LocalDate(Time)?\.now|ZonedDateTime\.now|Clock\b)')
TIME_COND = re.compile(r'isBefore|isAfter|compareTo|before\(|after\(|\bplus\w*\(|\bminus\w*\(|between\(|\s[<>]=?\s|isExpired|Duration')
RAND_RX = re.compile(r'new\s+Random\(|SecureRandom|Math\.random\(|ThreadLocalRandom|Random\.')
UUID_RX = re.compile(r'UUID\.randomUUID')


def detect_hard(chunks_raw, chunks_clean):
    reasons = []
    txt = '\n'.join(chunks_raw)
    ctxt = '\n'.join(chunks_clean)
    for name, rx in HARD:
        src = txt if name.startswith('SQL') else ctxt
        m = rx.search(src)
        if m:
            reasons.append(f'{name} [{m.group(0)[:40].strip()}]')
    tl = [ln for ln in ctxt.split('\n') if TIME_RX.search(ln) and TIME_COND.search(ln)]
    if tl:
        reasons.append('logic phụ thuộc thời gian thực [' + tl[0].strip()[:60] + ']')
    rl = [ln for ln in ctxt.split('\n') if RAND_RX.search(ln)]
    if rl:
        reasons.append('dùng ngẫu nhiên [' + rl[0].strip()[:60] + ']')
    return reasons


# ---------------------------------------------------------------- slice
def decl_type(f, recv, known=None):
    """Declared type of variable `recv` in `f`. With `known` (a type index), names starting with a
    lower-case letter are accepted too, but only if they are declared types of the app."""
    if known is None:
        if f.kotlin:
            m = re.search(r'\b' + re.escape(recv) + r'\s*:\s*([A-Z]\w*)', f.clean)
        else:
            m = re.search(r'\b([A-Z]\w*)(?:<[^;(){}=]*?>)?\s+' + re.escape(recv) + r'\b', f.clean)
        return m.group(1) if m else None
    rx = (r'\b' + re.escape(recv) + r'\s*:\s*([A-Za-z_]\w*)') if f.kotlin else \
        (r'\b([A-Za-z_]\w*)(?:<[^;(){}=]*?>)?\s+' + re.escape(recv) + r'\b')
    for m in re.finditer(rx, f.clean):
        if m.group(1)[:1].isupper() or m.group(1) in known:
            return m.group(1)
    return None


def _close(t, i, o='(', c=')'):
    """Index just after the bracket matching t[i] (t is comment/string-blanked text)."""
    d = 0
    for j in range(i, len(t)):
        if t[j] == o:
            d += 1
        elif t[j] == c:
            d -= 1
            if d == 0:
                return j + 1
    return len(t)


def blank_annotations(t):
    """Replace annotations (with balanced argument lists) by spaces, keeping offsets."""
    out, i = list(t), 0
    for m in re.finditer(r'@[\w.]+', t):
        if m.start() < i:
            continue
        k = m.end()
        while k < len(t) and t[k] in ' \t':
            k += 1
        e = _close(t, k) if k < len(t) and t[k] == '(' else m.end()
        for j in range(m.start(), e):
            if out[j] != '\n':
                out[j] = ' '
        i = e
    return ''.join(out)


class Slice:
    """Transitive closure from one handler method: called methods (by line range) plus referenced
    data types / repositories (whole files). `ctx` is the result of `build_index`.

    `lower_types=True` also follows type names starting with a lower-case letter (e.g. `class subProblem`)
    when they are declared in the app.
    `skip_signature=True` ignores call-like text in a method's own header (annotations + signature, up to the
    body's '{' or Kotlin '='). Otherwise the method's own name `foo(` counts as a call to `foo`, which pulls in
    every overload of the same name.
    Both flags are off by default so that tier 2b output is unchanged."""
    lower_types = False
    skip_signature = False

    def __init__(self, ctx, rp, s, e, lower_types=None, skip_signature=None):
        self.ctx = ctx
        if lower_types is not None:
            self.lower_types = lower_types
        if skip_signature is not None:
            self.skip_signature = skip_signature
        self.type_rx = re.compile(r'\b([A-Za-z_]\w+)\b' if self.lower_types else r'\b([A-Z]\w+)\b')
        self.meths = C.defaultdict(set)     # rp -> {(s,e)}
        self.whole = {}                     # rp -> depth
        self.seen = set()
        self.loc_cache = 0
        self.capped = False
        self.notes = []
        self.edges = set()                  # (from_rp, to_rp, kind)
        self.mcalls = set()                 # ((rp, s, e), (rp2, s2, e2))
        self.root = (rp, s, e)
        self._cur = (rp, s, e)
        self.pending = [(rp, s, e)]
        self.run()

    # -- edge recording (does not influence traversal)
    def _edge(self, src_rp, dst_rp, kind):
        if src_rp != dst_rp:
            self.edges.add((src_rp, dst_rp, kind))

    def _push(self, rp, a, b):
        self.pending.append((rp, a, b))
        self.mcalls.add((self._cur, (rp, a, b)))
        self._edge(self._cur[0], rp, 'calls')

    def loc(self):
        total = 0
        for rp, rs in self.meths.items():
            f = F.get(rp)
            if rp in self.whole:
                continue
            ls = set()
            for (s, e) in rs:
                ls.update(f.locs(s, e))
            total += len(ls)
        for rp in self.whole:
            total += sum(1 for c in F.get(rp).code if c)
        return total

    def add_whole(self, rp, depth):
        if rp in self.whole or depth > DEPTH_TYPES:
            return
        self.whole[rp] = depth
        self.ctx_queue.append((rp, depth))

    def run(self):
        self.ctx_queue = []
        steps = 0
        while self.pending or self.ctx_queue:
            steps += 1
            if steps % 20 == 0 and self.loc() > STOP_AT:
                self.capped = True
                return
            if self.pending:
                rp, s, e = self.pending.pop()
                key = (rp, s, e)
                if key in self.seen:
                    continue
                self.seen.add(key)
                self.meths[rp].add((s, e))
                self._cur = key
                self.expand_method(rp, s, e)
            else:
                rp, depth = self.ctx_queue.pop()
                self._cur = (rp, None, None)
                f = F.get(rp)
                for t in set(self.type_rx.findall(f.clean)):
                    self.consider_type(t, rp, f, depth + 1)

    def consider_type(self, t, from_rp, f, depth):
        ix_types, _ = self.ctx
        if t not in ix_types or BEHAV.search(t):
            return
        c = pick(ix_types[t], from_rp, f.imports)
        if c and c != from_rp:
            self._edge(from_rp, c, 'uses_type')
            self.add_whole(c, depth)

    def expand_method(self, rp, s, e):
        f = F.get(rp)
        txt = '\n'.join(f.cl[s - 1:e])
        raw = '\n'.join(f.lines[s - 1:e])
        # referenced data types
        for t in set(self.type_rx.findall(txt)):
            self.consider_type(t, rp, f, 1)
        # bean used in @PreAuthorize("@auth.x(...)")
        for m in re.finditer(r'@(\w+)\.(\w+)\s*\(', ' '.join(re.findall(r'@PreAuthorize\s*\(\s*"([^"]*)"', raw))):
            bean, meth = m.group(1), m.group(2)
            self.call_type(bean[:1].upper() + bean[1:], meth, rp, f)
        # calls (optionally only in the body, not in the method's own header)
        if self.skip_signature:
            hdr = blank_annotations(txt)
            po = hdr.find('(')
            pe = _close(hdr, po) if po >= 0 else 0
            ends = [pe + i for i in (hdr[pe:].find('{'),) if i >= 0]
            if f.kotlin:
                eq = re.search(r'(?<![=!<>])=(?![=>])', hdr[pe:])
                if eq:
                    ends.append(pe + eq.start())
            txt = txt[min(ends):] if ends else ''       # no body (interface / abstract): no calls
        for m in re.finditer(r'\b(\w+)\s*(?:\?\.|\.|::)\s*(\w+)\s*(?=[(<:]|\s*$)', txt):
            recv, meth = m.group(1), m.group(2)
            if recv in CALLKW:
                continue
            if recv == 'this':
                self.call_in_class(rp, meth, f)
                continue
            if recv[:1].isupper():
                t = recv
            elif self.lower_types:
                t = decl_type(f, recv, self.ctx[0]) or (recv if recv in self.ctx[0] else None)
            else:
                t = decl_type(f, recv)
            if t:
                self.call_type(t, meth, rp, f)
        for m in re.finditer(r'(?<![\w.])(\w+)\s*\(', txt):
            nm = m.group(1)
            if nm in CALLKW or nm[:1].isupper():
                continue
            self.call_in_class(rp, nm, f)

    def call_in_class(self, rp, meth, f):
        ms = f.methods().get(meth)
        if ms:
            for (a, b) in ms:
                self._push(rp, a, b)
            return
        # not in this file -> try direct supertypes (one level)
        ix_types, ix_impls = self.ctx
        m = re.search(r'\b(?:class|object)\s+\w+[^{=;]*', f.clean)
        if m:
            for sup in re.findall(r'\b([A-Z]\w*)', m.group(0)):
                if sup in ix_types:
                    c = pick(ix_types[sup], rp, f.imports)
                    if c and c != rp and meth in F.get(c).methods():
                        for (a, b) in F.get(c).methods()[meth]:
                            self._push(c, a, b)
                        return

    def call_type(self, t, meth, from_rp, f):
        ix_types, ix_impls = self.ctx
        if t not in ix_types:
            return
        c = pick(ix_types[t], from_rp, f.imports)
        if c:
            cf = F.get(c)
            if meth in cf.methods():
                for (a, b) in cf.methods()[meth]:
                    self._push(c, a, b)
            elif re.search(r'\binterface\s+' + re.escape(t) + r'\b', cf.clean) and re.search(r'(Repository|Dao|Mapper)$', t) and c not in self.whole:
                self.whole[c] = 1       # repository: CRUD methods inherited from the library -> take the whole interface
                self.ctx_queue.append((c, 1))
                self._edge(from_rp, c, 'calls')
        # implementations of an interface / abstract class
        for (nm, irp) in ix_impls.get(t, [])[:6]:
            if irp != c and meth in F.get(irp).methods():
                for (a, b) in F.get(irp).methods()[meth]:
                    self._push(irp, a, b)


SEC_COMPONENT = re.compile(r'\b([A-Z]\w*(?:Filter|Provider|EntryPoint|UserDetailsService|AuthenticationHandler|TokenService|JwtService))\b')


def attach_security_config(sl, ctx, base_name, from_rp):
    """Add a framework security config file (by basename) and the auth components it names to `sl`.
    Returns False if no such file is in the index."""
    cands = [p for ps in ctx[0].values() for p in ps if os.path.basename(p) == base_name]
    c = pick(cands, from_rp, set()) if cands else None
    if not c:
        return False
    sl.whole[c] = 0
    sl.meths[c].add((1, len(F.get(c).lines)))
    sl._edge(from_rp, c, 'secured_by')
    cf = F.get(c)
    for t in set(SEC_COMPONENT.findall(cf.clean)):
        if t in ctx[0]:
            cc = pick(ctx[0][t], c, cf.imports)
            if cc and cc not in sl.whole:
                sl.whole[cc] = 1
                sl.meths[cc].add((1, len(F.get(cc).lines)))
                sl._edge(c, cc, 'calls')
    return True


def fmt_ranges(sl):
    items = []
    for rp, rs in sorted(sl.meths.items()):
        if rp in sl.whole:
            continue
        merged = []
        for (s, e) in sorted(rs):
            if merged and s <= merged[-1][1] + 1:
                merged[-1][1] = max(merged[-1][1], e)
            else:
                merged.append([s, e])
        items.append(rp + ':' + ','.join(f'{a}-{b}' for a, b in merged))
    items += sorted(sl.whole)
    return items


def slice_text(sl):
    raw, cln = [], []
    for rp, rs in sl.meths.items():
        f = F.get(rp)
        if rp in sl.whole:
            continue
        for (s, e) in rs:
            raw.append('\n'.join(f.nl[s - 1:e]))
            cln.append('\n'.join(f.cl[s - 1:e]))
    for rp in sl.whole:
        f = F.get(rp)
        raw.append(f.nocomment)
        cln.append(f.clean)
    return raw, cln
