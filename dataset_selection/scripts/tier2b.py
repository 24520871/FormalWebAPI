"""Tầng 2b: đánh giá khả năng dịch sang Lean cho mỗi endpoint đã giữ ở Tầng 2.
Phân tích tĩnh bằng regex (không build/chạy). Usage: python -I -X utf8 tier2b.py <EMB_DIR> <OUT_DIR>"""
import json, re, os, sys, csv, glob, statistics, collections as C

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scan_sources as S

EMB, OUT = sys.argv[1], sys.argv[2]
SLICE_MAX = 1500        # ngưỡng của đề bài
STOP_AT = 5000          # dừng mở rộng để tiết kiệm thời gian (ghi rõ là cận dưới)
DEPTH_TYPES = 2
rows = json.load(open(f'{OUT}/_endpoints.json', encoding='utf-8'))
apps = {a['app']: a for a in json.load(open(f'{OUT}/_apps.json', encoding='utf-8')) if a['status'] != 'loại'}
rel = lambda p: os.path.relpath(p, EMB).replace(chr(92), '/')

# ---------------------------------------------------------------- phân tích file
TOK = re.compile(r'//[^\n]*|/\*.*?\*/|"""(?:.|\n)*?"""|"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'', re.S)


def blank(s):
    return re.sub(r'[^\n]', ' ', s)


class F:
    cache = {}

    def __init__(self, rp):
        self.rp = rp
        raw = open(S.lp(os.path.join(EMB, rp)), encoding='utf-8', errors='replace').read()
        self.raw = raw
        self.lines = raw.split('\n')

        def cl(m):
            t = m.group(0)
            return blank(t) if t.startswith(('//', '/*')) else blank(t)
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


# ---------------------------------------------------------------- chỉ mục kiểu của app
def build_index(root):
    types = C.defaultdict(list)       # simple -> [rp]
    impls = C.defaultdict(list)       # super simple -> [(cls, rp)]
    byfile = {}
    rx_t = re.compile(r'(?m)^[ \t]*(?:@\w+(?:\([^)]*\))?\s*)*(?:(?:public|protected|private|abstract|final|static|sealed|open|data|enum|internal|inline|value|annotation)\s+)*(class|interface|object|record)\s+(\w+)([^{=;]*)')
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
                raw = open(S.lp(p), encoding='utf-8', errors='replace').read()
            except Exception:
                continue
            for m in rx_t.finditer(raw):
                nm = m.group(2)
                types[nm].append(rp)
                for sup in re.findall(r'\b([A-Z]\w*)', m.group(3)):
                    if sup != nm:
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

# ---------------------------------------------------------------- nhận diện lý do "khó"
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
def decl_type(f, recv):
    if f.kotlin:
        m = re.search(r'\b' + re.escape(recv) + r'\s*:\s*([A-Z]\w*)', f.clean)
    else:
        m = re.search(r'\b([A-Z]\w*)(?:<[^;(){}=]*?>)?\s+' + re.escape(recv) + r'\b', f.clean)
    return m.group(1) if m else None


class Slice:
    def __init__(self, ctx, rp, s, e):
        self.ctx = ctx
        self.meths = C.defaultdict(set)     # rp -> {(s,e)}
        self.whole = {}                     # rp -> depth
        self.seen = set()
        self.loc_cache = 0
        self.capped = False
        self.notes = []
        self.pending = [(rp, s, e)]
        self.run()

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
        ix_types, ix_impls = self.ctx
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
                self.expand_method(rp, s, e)
            else:
                rp, depth = self.ctx_queue.pop()
                f = F.get(rp)
                for t in set(re.findall(r'\b([A-Z]\w+)\b', f.clean)):
                    self.consider_type(t, rp, f, depth + 1)

    def consider_type(self, t, from_rp, f, depth):
        ix_types, _ = self.ctx
        if t not in ix_types or BEHAV.search(t):
            return
        c = pick(ix_types[t], from_rp, f.imports)
        if c and c != from_rp:
            self.add_whole(c, depth)

    def expand_method(self, rp, s, e):
        ix_types, ix_impls = self.ctx
        f = F.get(rp)
        txt = '\n'.join(f.cl[s - 1:e])
        raw = '\n'.join(f.lines[s - 1:e])
        # kiểu dữ liệu được tham chiếu
        for t in set(re.findall(r'\b([A-Z]\w+)\b', txt)):
            self.consider_type(t, rp, f, 1)
        # bean trong @PreAuthorize("@auth.x(...)")
        for m in re.finditer(r'@(\w+)\.(\w+)\s*\(', ' '.join(re.findall(r'@PreAuthorize\s*\(\s*"([^"]*)"', raw))):
            bean, meth = m.group(1), m.group(2)
            self.call_type(bean[:1].upper() + bean[1:], meth, rp, f)
        # lời gọi
        for m in re.finditer(r'(?<![\w.])(?:(this)\s*\.\s*)?(\w+)\s*(?:\.\s*(\w+)\s*)?[(:]', txt):
            pass
        for m in re.finditer(r'\b(\w+)\s*(?:\?\.|\.|::)\s*(\w+)\s*(?=[(<:]|\s*$)', txt):
            recv, meth = m.group(1), m.group(2)
            if recv in CALLKW:
                continue
            if recv == 'this':
                self.call_in_class(rp, meth, f)
                continue
            t = recv if recv[:1].isupper() else decl_type(f, recv)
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
                self.pending.append((rp, a, b))
            return
        # lớp cha/ interface cùng file chưa xử lý -> thử supertypes (1 mức)
        ix_types, ix_impls = self.ctx
        m = re.search(r'\b(?:class|object)\s+\w+[^{=;]*', f.clean)
        if m:
            for sup in re.findall(r'\b([A-Z]\w*)', m.group(0)):
                if sup in ix_types:
                    c = pick(ix_types[sup], rp, f.imports)
                    if c and c != rp and meth in F.get(c).methods():
                        for (a, b) in F.get(c).methods()[meth]:
                            self.pending.append((c, a, b))
                        return

    def call_type(self, t, meth, from_rp, f):
        ix_types, ix_impls = self.ctx
        if t not in ix_types:
            return
        c = pick(ix_types[t], from_rp, f.imports)
        found = False
        if c:
            cf = F.get(c)
            if meth in cf.methods():
                for (a, b) in cf.methods()[meth]:
                    self.pending.append((c, a, b))
                found = True
            elif re.search(r'\binterface\s+' + re.escape(t) + r'\b', cf.clean) and re.search(r'(Repository|Dao|Mapper)$', t) and c not in self.whole:
                self.whole[c] = 1       # repository: phương thức CRUD kế thừa từ thư viện -> lấy cả interface
                self.ctx_queue.append((c, 1))
        # triển khai của interface/lớp trừu tượng
        for (nm, irp) in ix_impls.get(t, [])[:6]:
            if irp != c and meth in F.get(irp).methods():
                for (a, b) in F.get(irp).methods()[meth]:
                    self.pending.append((irp, a, b))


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


# ---------------------------------------------------------------- framework, test
def app_build_info(root):
    txt = ''
    n = 0
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d not in ('src', '.git', 'node_modules', 'target', 'build')]
        for f in fn:
            if f in ('pom.xml', 'build.gradle', 'build.gradle.kts'):
                try:
                    txt += open(S.lp(os.path.join(dp, f)), encoding='utf-8', errors='replace').read().lower()
                except Exception:
                    pass
                n += 1
        if n > 60:
            break
    return txt


def framework_of(f, build):
    imps = ' '.join(f.imports) if f else ''
    if 'org.springframework.web' in imps or (f and re.search(r'@(RestController|RequestMapping|GetMapping)', f.raw)):
        return 'Spring Boot' if 'spring-boot' in build else 'Spring MVC (không thấy spring-boot trong build)'
    if 'ws.rs' in imps:
        if 'dropwizard' in build:
            return 'Dropwizard (JAX-RS/Jersey)'
        if 'jersey' in build or 'resteasy' in build:
            return 'JAX-RS (Jersey/RESTEasy)' + (' trên Spring' if 'spring' in build else '')
        return 'JAX-RS'
    return 'không rõ'


TESTCACHE = {}


def test_files_of(app_root):
    if app_root in TESTCACHE:
        return TESTCACHE[app_root]
    L = []
    for dp, dn, fn in os.walk(app_root):
        d = dp.replace(chr(92), '/')
        if re.search(r'/(target|build|node_modules|\.git)(/|$)', d):
            continue
        if '/src/test' in d or '/test/' in d or d.endswith('/test'):
            for f in fn:
                if f.endswith(('.java', '.kt')):
                    p = os.path.join(dp, f)
                    try:
                        L.append((rel(p), open(S.lp(p), encoding='utf-8', errors='replace').read()))
                    except Exception:
                        pass
    TESTCACHE[app_root] = L
    return L


# ---------------------------------------------------------------- chạy
by_app = C.defaultdict(list)
for r in rows:
    if r['decision'] == 'giữ':
        by_app[r['app']].append(r)
NEW = ['language', 'framework', 'slice_files', 'slice_loc', 'auth_location', 'translatable', 'hard_reasons', 'has_tests', 'test_files', 'runnable', 'ghi_chu']
for r in rows:
    for k in NEW:
        r[k] = ''
for app, L in by_app.items():
    a = apps[app]
    root = os.path.join(EMB, a['source_dir'])
    ctx = build_index(root)
    build = app_build_info(root)
    tests = test_files_of(root)
    runnable = 'yes' if os.path.exists(f'{EMB}/dockerfiles/{app}.dockerfile') and os.path.exists(f'{EMB}/dockerfiles/{app}.yaml') else 'no'
    exts = C.Counter(re.search(r'\.(java|kt)', r['source_files']).group(1) for r in L if re.search(r'\.(java|kt)', r['source_files']))
    app_lang = 'Kotlin' if exts.get('kt', 0) > exts.get('java', 0) else 'Java'
    for r in L:
        notes = []
        m = re.search(r'controller (\S+):(\d+)-(\d+)', r['source_files'])
        r['runnable'] = runnable
        # --- auth_location
        ev = r['auth_evidence']
        al = ''
        if r['requires_auth'] == 'no':
            al = 'none'
        elif r['requires_auth'] == 'yes':
            if 'OpenAPI security' in ev:
                al = 'không rõ (chỉ thấy trong OpenAPI)'
            elif re.search(r'annotation|@|service ', ev):
                al = 'annotation'
            else:
                al = 'framework_config'
            if r['ownership_check'] == 'yes':
                al += '+code'
        else:
            al = 'không rõ'
        r['auth_location'] = al
        if not m:
            r['language'] = app_lang + ' (suy ra theo app)'
            r['framework'] = framework_of(None, build)
            r['slice_files'] = 'không xác định'
            r['slice_loc'] = ''
            r['translatable'] = 'không rõ'
            r['hard_reasons'] = 'không khớp được handler từ mã nguồn (giới hạn của công cụ khớp, không phải kết luận về code)'
            r['has_tests'] = 'không rõ'
            r['ghi_chu'] = 'Theo quy tắc, lát cắt không xác định có thể là "no"; ở đây ghi "không rõ" vì nguyên nhân là heuristic khớp OpenAPI-controller. Cần xác định handler thủ công.'
            continue
        hrp, hs, he = m.group(1), int(m.group(2)), int(m.group(3))
        hf = F.get(hrp)
        r['language'] = 'Kotlin' if hrp.endswith('.kt') else 'Java'
        r['framework'] = framework_of(hf, build)
        # slice
        # mở rộng đầu để lấy cả annotation phía trên
        sl = Slice(ctx, hrp, hf._ann_start(hs), he)
        # cấu hình security áp lên endpoint
        sec = re.search(r'security (\S+?\.(?:java|kt))', r['source_files']) or re.search(r'(\w+\.(?:java|kt))[: ]', ev if al.startswith('framework_config') else '')
        if al.startswith('framework_config') and sec:
            base = os.path.basename(sec.group(1))
            cands = [p for ps in ctx[0].values() for p in ps if os.path.basename(p) == base]
            c = pick(cands, hrp, set()) if cands else None
            if c:
                sl.whole[c] = 0
                sl.meths[c].add((1, len(F.get(c).lines)))
                cf = F.get(c)
                for t in set(re.findall(r'\b([A-Z]\w*(?:Filter|Provider|EntryPoint|UserDetailsService|AuthenticationHandler|TokenService|JwtService))\b', cf.clean)):
                    if t in ctx[0]:
                        cc = pick(ctx[0][t], c, cf.imports)
                        if cc and cc not in sl.whole:
                            sl.whole[cc] = 1
                            sl.meths[cc].add((1, len(F.get(cc).lines)))
                notes.append('auth chỉ ở cấu hình framework (' + base + '); filter/provider tên *Filter/*Provider được tính nếu tìm thấy')
            else:
                notes.append('không tìm thấy file security config trong app để đưa vào lát cắt')
        for rp in list(sl.whole):
            sl.meths.setdefault(rp, set())
        loc = sl.loc()
        files = fmt_ranges(sl)
        r['slice_files'] = ' ; '.join(files[:30]) + (f' ; (+{len(files) - 30} file khác)' if len(files) > 30 else '')
        r['slice_loc'] = loc
        if sl.capped:
            notes.append(f'dừng mở rộng khi slice_loc > {STOP_AT}; giá trị thật >= {loc}')
        raw, cln = slice_text(sl)
        reasons = detect_hard(raw, cln)
        # ghi chú không chặn
        ctext = '\n'.join(cln)
        if UUID_RX.search(ctext):
            notes.append('dùng UUID.randomUUID (không rõ có quyết định logic)')
        if TIME_RX.search(ctext) and not any('thời gian' in x for x in reasons):
            notes.append('có dùng thời gian hiện tại (không thấy dùng trong điều kiện so sánh)')
        # cond trong method-level
        mtext = '\n'.join('\n'.join(F.get(rp).cl[s - 1:e]) for rp, rs in sl.meths.items() if rp not in sl.whole for (s, e) in rs)
        nconds = len(re.findall(r'\b(if|switch|when)\b|&&|\|\||\?\s*[^:]*:', mtext))
        hbody = '\n'.join(hf.cl[hs - 1:he])
        outbound = any(x.startswith('gọi HTTP/RPC') for x in reasons)
        static = re.fullmatch(r'\s*', '') is None and r['method'] == 'GET' and bool(re.search(r'\{\s*return\s+("[^"]*"|\w+(\.\w+)*|null|true|false|\d+)\s*;\s*\}\s*$', re.sub(r'\s+', ' ', hbody)) and len(sl.meths) == 1)
        if loc > SLICE_MAX:
            reasons.append(f'vượt ngưỡng {SLICE_MAX} dòng (slice_loc={loc}{"+" if sl.capped else ""})')
        if static:
            r['translatable'] = 'no'
            reasons.append('endpoint chỉ trả dữ liệu tĩnh/hằng số')
        elif outbound and nconds == 0:
            r['translatable'] = 'no'
            reasons.append('logic gần như nằm ngoài app (chỉ chuyển tiếp request)')
        elif reasons:
            r['translatable'] = 'khó'
        else:
            r['translatable'] = 'yes'
        r['hard_reasons'] = ' ; '.join(reasons)
        if r['requires_auth'] == 'không rõ':
            notes.append('auth không rõ (xem Tầng 2)')
        # tests
        found = []
        cname = os.path.splitext(os.path.basename(hrp))[0]
        meth = r.get('handler') or ''
        first_svc = re.search(r'service (\S+?)\.(?:java|kt)', r['source_files'])
        svc_name = os.path.splitext(os.path.basename(first_svc.group(1)))[0] if first_svc else ''
        sm = re.search(r'\b(\w*[sS]ervice\w*|\w*[mM]anager|\w*[Rr]epository)\s*\.\s*(\w+)\s*\(', hbody)
        pstat = re.split(r'/\{', r['path'])[0].rstrip('/')
        for trp, tt in tests:
            kinds = []
            if re.search(r'\b' + re.escape(cname) + r'\b', tt) and meth and re.search(r'\.\s*' + re.escape(meth) + r'\s*\(', tt):
                kinds.append('controller.method')
            if svc_name and sm and re.search(r'\b' + re.escape(svc_name) + r'\b', tt) and re.search(r'\.\s*' + re.escape(sm.group(2)) + r'\s*\(', tt):
                kinds.append('service.method')
            if len(pstat.strip('/').split('/')) >= 2 and ('"' + pstat) in tt.replace("'", '"') and (r['method'].lower() in tt.lower()):
                kinds.append('path')
            if kinds:
                found.append(f"{trp} [{'+'.join(kinds)}]")
            if len(found) >= 4:
                break
        r['has_tests'] = 'yes' if found else 'no'
        r['test_files'] = ' ; '.join(found)
        r['ghi_chu'] = ' | '.join(notes)
    print(app, 'xong', len(L), 'endpoint; file đã phân tích:', len(F.cache), file=sys.stderr)
    F.cache.clear()

with open(f'{OUT}/endpoints.csv', 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)
json.dump(rows, open(f'{OUT}/_endpoints.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
