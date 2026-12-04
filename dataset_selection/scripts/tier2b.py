"""Tầng 2b: đánh giá khả năng dịch sang Lean cho mỗi endpoint đã giữ ở Tầng 2.
Phân tích tĩnh bằng regex (không build/chạy). Usage: python -I -X utf8 tier2b.py <EMB_DIR> <OUT_DIR>"""
import json, re, os, sys, csv, glob, statistics, collections as C


EMB, OUT = sys.argv[1], sys.argv[2]
SLICE_MAX = 1500        # ngưỡng của đề bài
rows = json.load(open(f'{OUT}/_endpoints.json', encoding='utf-8'))
apps = {a['app']: a for a in json.load(open(f'{OUT}/_apps.json', encoding='utf-8')) if a['status'] != 'loại'}
rel = lambda p: os.path.relpath(p, EMB).replace(chr(92), '/')

# Bộ cắt slice dùng chung với pipeline (P1): pipeline/scripts/jslice.py
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'pipeline', 'scripts'))
import jslice as J
from jslice import F, Slice, build_index, pick, detect_hard, fmt_ranges, slice_text, STOP_AT, TIME_RX, UUID_RX
F.base = EMB


# ---------------------------------------------------------------- framework, test
def app_build_info(root):
    txt = ''
    n = 0
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d not in ('src', '.git', 'node_modules', 'target', 'build')]
        for f in fn:
            if f in ('pom.xml', 'build.gradle', 'build.gradle.kts'):
                try:
                    txt += open(J.lp(os.path.join(dp, f)), encoding='utf-8', errors='replace').read().lower()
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
                        L.append((rel(p), open(J.lp(p), encoding='utf-8', errors='replace').read()))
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
            if J.attach_security_config(sl, ctx, base, hrp):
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
