"""Quét controller (Spring/JAX-RS, Java/Kotlin) -> danh sách method có HTTP mapping. Chỉ đọc file.
Usage: python -I -X utf8 scan_sources.py <EMB_DIR> <app_json> -> in JSON ra stdout (list)"""
import re, os, sys, json

HTTP = {'GetMapping':'GET','PostMapping':'POST','PutMapping':'PUT','PatchMapping':'PATCH','DeleteMapping':'DELETE',
        'GET':'GET','POST':'POST','PUT':'PUT','PATCH':'PATCH','DELETE':'DELETE','HEAD':'HEAD'}
ANN = re.compile(r'@(GetMapping|PostMapping|PutMapping|PatchMapping|DeleteMapping|RequestMapping|GET|POST|PUT|PATCH|DELETE|HEAD|Path)\b')

def lp(p):
    a = os.path.abspath(p)
    return (chr(92)*2 + '?' + chr(92) + a) if os.name == 'nt' else a

def balanced(t, i, o='(', c=')'):
    """t[i]==o -> index after matching c (string-literal aware)"""
    d = 0; j = i; instr = None
    while j < len(t):
        ch = t[j]
        if instr:
            if ch == chr(92): j += 1
            elif ch == instr: instr = None
        elif ch in '"\'': instr = ch
        elif ch == o: d += 1
        elif ch == c:
            d -= 1
            if d == 0: return j + 1
        j += 1
    return len(t)

def strings(s): return re.findall(r'"([^"]*)"', s)

def parse_file(path, rel):
    t = open(lp(path), encoding='utf-8', errors='replace').read()
    if not re.search(r'@(RestController|Controller|Path|RequestMapping|GetMapping|PostMapping)\b|@(GET|POST)\b', t): return []
    line_of = lambda off: t.count('\n', 0, off) + 1
    anns = []
    for m in ANN.finditer(t):
        k = m.end(); args = ''
        if k < len(t) and t[k] == '(' : e = balanced(t, k); args = t[k:e]
        else: e = k
        anns.append((m.start(), e, m.group(1), args))
    # class-level: annotation followed (after other annotations/modifiers) by class/interface/object
    def next_decl(e):
        sub = t[e:e+1500]
        mm = re.match(r'(?:\s|@[\w.]+(?:\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\))?|public|abstract|open|data|private|final|internal|protected|static|sealed)*\b(class|interface|object|fun|[\w<>\[\],.? ]+?\s+\w+\s*\()', sub)
        if not mm: return None
        g = mm.group(1)
        return 'class' if g in ('class','interface','object') else 'method'
    # class prefix + class-level annotation text
    cls_prefix = ''; cls_ann = ''
    cm = re.search(r'\b(class|interface|object)\s+\w+', t)
    pre = t[:cm.start()] if cm else ''
    # annotation region before first class decl
    imp_end = max([m.end() for m in re.finditer(r'^(import|package)\s.*$', pre, re.M)] or [0])
    cls_ann = pre[imp_end:]
    for (s, e, name, args) in anns:
        if s >= imp_end and s < (cm.start() if cm else 0) and name in ('RequestMapping', 'Path'):
            ss = strings(args); cls_prefix = ss[0] if ss else ''
    res = []
    for (s, e, name, args) in anns:
        if cm and s < cm.start(): continue
        if name == 'Path':   # method-level @Path handled together with verb annotation
            continue
        verbs = []
        if name == 'RequestMapping':
            verbs = re.findall(r'RequestMethod\.(\w+)', args) or ['ANY']
        else: verbs = [HTTP[name]]
        # annotation block of this member: text back to previous member end
        back = t[max(0, s-1500):s]
        cut = max(back.rfind('}\n'), back.rfind(';\n'), back.rfind('{\n'))
        before = back[cut+1:] if cut >= 0 else back
        # find signature
        rest_start = e
        after = t[e:e+2500]
        mm = re.search(r'(?:\bfun\s+(?:<[^>]*>\s*)?(\w+)\s*\(|[\w<>\[\],.? ]+?\s+(\w+)\s*\()', re.sub(r'@[\w.]+(?:\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\))?', lambda x: ' '*len(x.group(0)), after))
        if not mm: continue
        mname = mm.group(1) or mm.group(2)
        po = e + mm.end() - 1
        pe = balanced(t, po)
        params = t[po:pe]
        mid = t[e:po]  # annotations between mapping and signature (e.g. @Path, @PreAuthorize)
        hdr_end = pe
        bm = re.search(r'[{=]', t[pe:pe+400])
        body = ''
        if bm:
            bi = pe + bm.start()
            if t[bi] == '{': be = balanced(t, bi, '{', '}'); body = t[bi:be]
            else: body = t[bi:bi+1200]
        blk = before + t[s:e] + mid
        mp = ''
        if name in ('RequestMapping','GetMapping','PostMapping','PutMapping','PatchMapping','DeleteMapping'):
            ss = strings(args); mp = ss[0] if ss else ''
        else:
            pm = re.search(r'@Path\s*\(([^)]*)\)', before + mid + t[s:e])
            mp = (strings(pm.group(1)) or [''])[0] if pm else ''
        for v in verbs:
            res.append(dict(file=rel, line=line_of(s), end_line=line_of(max(s, min(len(t), pe + len(body)))), verb=v,
                            path=('/' + cls_prefix.strip('/') + '/' + mp.strip('/')).replace('//','/').rstrip('/') or '/',
                            method=mname, annotations=blk, params=params, body=body, cls_ann=cls_ann[-1500:]))
    return res

def scan(root, emb):
    out = []
    for dp, dn, fn in os.walk(root):
        if re.search(r'/(test|tests|node_modules|\.git|target|build)(/|$)', dp.replace(chr(92), '/')): continue
        for f in fn:
            if f.endswith(('.java', '.kt')):
                p = os.path.join(dp, f)
                try: out += parse_file(p, os.path.relpath(p, emb).replace(chr(92), '/'))
                except Exception as ex: print('ERR', p, ex, file=sys.stderr)
    return out

if __name__ == '__main__':
    emb, root = sys.argv[1], sys.argv[2]
    r = scan(os.path.join(emb, root), emb)
    json.dump(r, sys.stdout, ensure_ascii=False)
