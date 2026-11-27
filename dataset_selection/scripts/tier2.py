"""Tầng 2: lọc endpoint. Chỉ đọc file. Usage: python -I -X utf8 tier2.py <EMB_DIR> <OUT_DIR>"""
import json, re, os, sys, csv, glob
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scan_sources as S
EMB, OUT = sys.argv[1], sys.argv[2]
BS = chr(92)
apps = [a for a in json.load(open(f'{OUT}/_apps.json', encoding='utf-8')) if a['status'] != 'loại']


# ---------- app-level auth rules (đọc từ cấu hình security; evidence = file:dòng)
def ant(p):
    p = re.sub(r'[{][^}]*[}]', '@@V@@', p)
    p = p.replace('/**', '@@D@@').replace('**', '@@S@@').replace('*', '@@S@@')
    p = p.replace('@@V@@', '[^/]+').replace('@@D@@', '(/.*)?').replace('@@S@@', '[^/]*')
    return re.compile('^' + p + '$', re.I)


def R(rules, default=None):
    comp = [(v, ant(p), val, ev) for v, p, val, ev in rules]

    def f(verb, path):
        for v, rx, val, ev in comp:
            if (v == '*' or v == verb) and rx.match(path):
                return val, ev
        return default
    return f


MK = 'SecurityConfiguration.java'
SEC = {
    'blogapi': R([('GET', '/blogapi.json', 'no', 'SecutiryConfig.java:53'), ('GET', '/api/**', 'no', 'SecutiryConfig.java:54 (GET /api/** permitAll)'),
                  ('POST', '/api/auth/**', 'no', 'SecutiryConfig.java:55'), ('*', '/**', 'yes', 'SecutiryConfig.java:57 (anyRequest authenticated)')]),
    'proxyprint': R([('*', '/api/**', 'yes', 'WebSecurityConfig.java:49 (/api/** hasRole USER)')], ('no', 'WebSecurityConfig.java:46-49 (chỉ /api/** bị bảo vệ)')),
    'testing-system': R([('*', '/auth/**', 'no', 'SecurityConfig.java:28 WHITE_LIST_URL'), ('*', '/test-taker/register', 'no', 'SecurityConfig.java:29'),
                         ('*', '/public', 'no', 'SecurityConfig.java:31'), ('*', '/error', 'no', 'SecurityConfig.java:30'),
                         ('*', '/admin/**', 'yes', 'SecurityConfig.java:79 hasRole ADMIN'), ('*', '/test-taker/**', 'yes', 'SecurityConfig.java:80'),
                         ('*', '/**', 'yes', 'SecurityConfig.java:81 anyRequest authenticated')]),
    'flight-search-api': R([('POST', '/api/v1/authentication/**', 'no', 'SecurityConfig.java:72'), ('*', '/actuator/**', 'no', 'SecurityConfig.java:79'),
                            ('*', '/**', 'yes', 'SecurityConfig.java:80 anyRequest authenticated')]),
    'market': R([('*', '/customer', 'yes', 'market-rest/.../RestSecurityConfig.java:13 (/customer** hasRole USER)')],
                ('không rõ', 'RestSecurityConfig.java:13 chỉ khai báo /customer**; các path con/khác không rõ')),
    'webgoat': R([('*', '/actuator/**', 'no', 'WebSecurityConfig.java:59-71 permitAll'), ('*', '/registration', 'no', 'WebSecurityConfig.java:67'),
                  ('*', '/**', 'yes', 'WebSecurityConfig.java:72-73 anyRequest authenticated')]),
    'microcks': R([('GET', '/api/services/*', 'yes', MK + ':91 (chỉ khi keycloak.enabled=true)'),
                   ('*', '/api/services', 'yes', MK + ':92 (keycloak)'), ('*', '/api/jobs', 'yes', MK + ':92 (keycloak)'),
                   ('*', '/api/jobs/*', 'yes', MK + ':92 (keycloak)'), ('*', '/api/services/*', 'yes', MK + ':93 (keycloak)'),
                   ('*', '/api/services/*/*', 'yes', MK + ':94 (keycloak)'), ('*', '/api/jobs/*/*', 'yes', MK + ':95 (keycloak)'),
                   ('*', '/api/artifact/*', 'yes', MK + ':96 (keycloak)'), ('*', '/api/import', 'yes', MK + ':97 (keycloak)'),
                   ('*', '/api/export', 'yes', MK + ':97 (keycloak)'), ('*', '/api/secrets', 'yes', MK + ':98-100 (keycloak)'),
                   ('*', '/api/secrets/*', 'yes', MK + ':99-102 (keycloak)')],
                  ('no', MK + ':102/109 (anyRequest permitAll)')),
    'komga': R([('*', '/api/v1/claim', 'no', 'SecurityConfiguration.kt:87'), ('*', '/api/v1/oauth2/providers', 'no', 'SecurityConfiguration.kt:89'),
                ('*', '/api/v1/client-settings/global/list', 'no', 'SecurityConfiguration.kt:91 (kiểm tra trong controller)'),
                ('*', '/api/v1/books/{b}/resource/**', 'no', 'SecurityConfiguration.kt:93'), ('*', '/api/v1/fonts/resource/**', 'no', 'SecurityConfiguration.kt:95'),
                ('*', '/opds/v2/auth', 'no', 'SecurityConfiguration.kt:97'), ('*', '/api/**', 'yes', 'SecurityConfiguration.kt:104-108 authenticated'),
                ('*', '/opds/**', 'yes', 'SecurityConfiguration.kt:104-108'), ('*', '/sse/**', 'yes', 'SecurityConfiguration.kt:104-108')]),
    'jasper': R([('*', '/api/**', 'no', 'SecurityConfiguration.java:128 (permitAll ở filter-chain; quyền do @PreAuthorize ở method, nếu có)')]),
    'ocvn': R([('*', '/api/**', 'yes', 'WebSecurityConfig.java:93 anyRequest authenticated (trừ allowedApiEndpoints.properties và khi SecurityUtil.getDisabledApiSecurity)')]),
    'traccar': R([], ('yes', 'SecurityRequestFilter.java:101 (mặc định yêu cầu auth, trừ method có @PermitAll)')),
}
ocvn_allowed = []
try:
    t = open(glob.glob(f'{EMB}/jdk_8_maven/cs/rest-gui/ocvn/web/src/main/resources/allowedApiEndpoints.properties')[0], encoding='utf-8').read()
    for x in t.split('=', 1)[1].split('\n'):
        x = x.strip().rstrip(BS).strip().rstrip(',').strip()
        if x:
            ocvn_allowed.append(x)
except Exception:
    pass

NO_ANN = re.compile(r'@(Unprotected|PermitAll)\b|@PreAuthorize\s*\(\s*"permitAll\(\)"')
YES_ANN = re.compile(r'@(Protected|ProtectedWithClaims|Secured|RolesAllowed|PreAuthorize|Permissions|Auth|RequireAuth\w*|DenyAll)\b|@AuthenticationPrincipal|@Context\s+SecurityContext|\bPrincipal\s+\w+|\bAuthentication\s+\w+')
PRINC = re.compile(r'Principal|SecurityContext|getCurrentUser|CurrentUser|authResult|@Auth\b|Authentication\b|UserPrincipal|getLoggedIn|getUsername|InnloggetBruker|innloggetBruker|getOwner|isOwner|ownerId|sjekkTilgang|canAccess|hasAccess|checkAccess|\bAccount\s+account|\bUser\s+user\b|userId')
VALID_ANN = re.compile(r'@(Valid|Validated|NotNull|NotBlank|NotEmpty|Size|Min|Max|Pattern|Email|Positive|Range|DecimalMin|DecimalMax|Length)\b')
VALID_BODY = re.compile(r'BadRequest|IllegalArgumentException|ValidationException|BAD_REQUEST|checkArgument|Preconditions|Assert\.|InvalidRequest|ConstraintViolation|status\(400')
EXCL_PATH = re.compile(r'(^|/)(health|healthz|healthcheck|actuator|metrics|swagger|swagger-ui|swagger\.json|api-docs|openapi|info|ping|isAlive|isReady)(/|\.|$)', re.I)
STATIC_BODY = re.compile(r'^\{\s*return\s+("[^"]*"|\w+(\.\w+)*|null|true|false|\d+)\s*;\s*\}$|^=\s*("[^"]*"|\w+)\s*$', re.S)


def norm(p):
    p = re.sub(r'\{[^}/]*\}', '{}', p)
    p = re.sub(r'/:\w+', '/{}', p)
    return re.sub(r'/+', '/', p).rstrip('/').lower() or '/'


def resolve(d, node, depth=0, seen=()):
    if not isinstance(node, dict) or depth > 4:
        return node
    if '$ref' in node:
        ref = node['$ref']
        if ref in seen:
            return {}
        cur = d
        for part in ref.lstrip('#/').split('/'):
            cur = cur.get(part, {}) if isinstance(cur, dict) else {}
        return resolve(d, cur, depth + 1, seen + (ref,))
    return node


CKEYS = ('minimum', 'maximum', 'minLength', 'maxLength', 'pattern', 'enum', 'minItems', 'maxItems', 'exclusiveMinimum', 'exclusiveMaximum', 'multipleOf')


def schema_constraints(d, sch, depth=0):
    out = []
    sch = resolve(d, sch, 0)
    if not isinstance(sch, dict) or depth > 3:
        return out
    for k in CKEYS:
        if k in sch:
            out.append(k)
    if sch.get('required') and isinstance(sch['required'], list):
        out.append('required:' + ','.join(sch['required'][:4]))
    for pn, pv in (sch.get('properties') or {}).items():
        out += [f'{pn}.{c}' for c in schema_constraints(d, pv, depth + 1)][:3]
    if 'items' in sch:
        out += schema_constraints(d, sch['items'], depth + 1)
    return out[:6]


def op_constraints(d, op, pathitem):
    c = []
    for p in (pathitem.get('parameters') or []) + (op.get('parameters') or []):
        p = resolve(d, p)
        if not isinstance(p, dict):
            continue
        if p.get('in') in ('query', 'header', 'cookie') and p.get('required'):
            c.append(f"{p.get('in')}:{p.get('name')} required")
        sc = schema_constraints(d, p.get('schema') or {k: v for k, v in p.items() if k in CKEYS})
        c += [f"{p.get('name')}.{x}" for x in sc]
        if p.get('in') == 'body':
            c += ['body.' + x for x in schema_constraints(d, p.get('schema') or {})]
    rb = resolve(d, op.get('requestBody') or {})
    if rb:
        if rb.get('required'):
            c.append('body required')
        for mt in (rb.get('content') or {}).values():
            c += ['body.' + x for x in schema_constraints(d, mt.get('schema') or {})]
    return c


def svc_index(root):
    idx = {}
    for dp, dn, fn in os.walk(root):
        if re.search(r'/(test|tests|target|build)(/|$)', dp.replace(BS, '/')):
            continue
        for f in fn:
            if f.endswith(('.java', '.kt')) and re.search(r'Service|Manager|Facade|Logic|Handler|Dao|Repository', f):
                p = os.path.join(dp, f)
                rel = os.path.relpath(p, EMB).replace(BS, '/')
                for i, ln in enumerate(open(S.lp(p), encoding='utf-8', errors='replace'), 1):
                    s = ln.strip()
                    if s.startswith(('//', '*', 'import', 'return', '@')):
                        continue
                    m = re.search(r'(?:\bfun\s+(?:<[^>]*>\s*)?|\b(?:public|protected|private|default)\s+[\w<>\[\],.? ]+?\s+|[\w>\]]\s+)(\w+)\s*\(', ln)
                    if m:
                        idx.setdefault(m.group(1), []).append((rel, i, f))
    return idx


rows = []
for a in apps:
    name = a['app']
    oas = json.load(open(f"{EMB}/openapi/{name}.json", encoding='utf-8'))
    src = S.scan(f"{EMB}/{a['source_dir']}", EMB)
    idx = svc_index(f"{EMB}/{a['source_dir']}")
    gsec = bool(oas.get('security'))
    base = ''
    if oas.get('servers'):
        base = re.sub(r'^https?://[^/]+', '', oas['servers'][0].get('url', '')).rstrip('/')
    if oas.get('basePath'):
        base = oas['basePath'].rstrip('/')
    bysrc = {}
    for s in src:
        bysrc.setdefault((s['verb'], norm(s['path'])), []).append(s)
    nmiss = 0
    for p, item in oas.get('paths', {}).items():
        for verb in ('get', 'post', 'put', 'patch', 'delete', 'head'):
            op = item.get(verb)
            if not isinstance(op, dict):
                continue
            V = verb.upper()
            full = norm(base + p)
            bare = norm(p)
            cands = bysrc.get((V, full)) or bysrc.get((V, bare)) or bysrc.get(('ANY', full)) or []
            if not cands:
                cands = [s for (v, sp), L in bysrc.items() if v in (V, 'ANY') and len(sp) > 3 and (full.endswith(sp) or sp.endswith(bare)) for s in L]
            if len(cands) > 1:
                oid = op.get('operationId') or ''
                best = [s for s in cands if oid == s['method'] or oid.startswith(s['method'])]
                cands = best or cands[:1]
            h = cands[0] if cands else None
            if not h:
                nmiss += 1
            cls = h['cls_ann'] if h else ''
            svc = ''
            if h:
                m = re.search(r'\b(\w*[sS]ervice\w*|\w*[mM]anager|\w*[Rr]epository|\w*[Ff]acade)\s*\.\s*(\w+)\s*\(', h['body'])
                if m and m.group(2) in idx:
                    cand = idx[m.group(2)]
                    key = m.group(1)[:1].upper() + m.group(1)[1:]
                    pick = [c for c in cand if key in c[2]] or cand
                    svc = f"{pick[0][0]}:{pick[0][1]}"
            svc_ann = ''
            if svc:
                sfile, sline = svc.rsplit(':', 1)
                try:
                    L = open(S.lp(os.path.join(EMB, sfile)), encoding='utf-8', errors='replace').read().splitlines()
                    k = int(sline) - 2
                    acc = []
                    while k >= 0 and int(sline) - k < 12:
                        t = L[k].strip()
                        if t == '}' or t.endswith(';') or t.endswith('{') and not t.startswith('@') and 'extraTags' not in t and '=' not in t:
                            break
                        acc.append(t)
                        k -= 1
                    svc_ann = chr(10).join(acc)
                except Exception as ex:
                    print('SVCERR', svc, ex, file=sys.stderr)
            auth, aev = 'không rõ', 'không xác định được từ OpenAPI/mã nguồn'
            if h and NO_ANN.search(h['annotations']):
                auth, aev = 'no', f"{h['file']}:{h['line']} (@Unprotected/@PermitAll)"
            elif h and YES_ANN.search(h['annotations'] + h['params']):
                auth, aev = 'yes', f"{h['file']}:{h['line']} (annotation/param auth)"
            elif h and NO_ANN.search(cls):
                auth, aev = 'no', f"{h['file']} (class-level @Unprotected/@PermitAll)"
            elif h and YES_ANN.search(cls):
                auth, aev = 'yes', f"{h['file']} (class-level annotation)"
            elif svc_ann and re.search(r'@(PreAuthorize|Secured|RolesAllowed)', svc_ann):
                auth, aev = 'yes', f"service {svc} (@PreAuthorize/@Secured ở lớp service)"
            elif isinstance(op.get('security'), list) and op['security']:
                auth, aev = 'yes', 'OpenAPI security (operation)'
            elif op.get('security') == []:
                auth, aev = 'no', 'OpenAPI security: [] (operation override)'
            elif name in SEC:
                res = SEC[name](V, full)
                if res:
                    auth, aev = res
                if name == 'ocvn' and any(ant(x).match(full) for x in ocvn_allowed):
                    auth, aev = 'no', 'allowedApiEndpoints.properties (+WebSecurityConfig.java:79-84 web.ignoring)'
            elif gsec and name not in ('gravitee', 'familie-ba-sak', 'tiltaksgjennomforing'):
                auth, aev = 'yes', 'OpenAPI security (global)'
            elif name in ('scout-api', 'pay-publicapi', 'quartz-manager', 'commafeed') and h:
                auth, aev = 'no', f"{h['file']}:{h['line']} (không có @Auth / security)"
            cs = op_constraints(oas, op, item)
            src_cs = []
            if h:
                if VALID_ANN.search(h['params']):
                    src_cs.append('annotation validation')
                if VALID_BODY.search(h['body']):
                    src_cs.append('kiểm tra thủ công trong code')
            allc = cs + src_cs
            pathids = re.findall(r'\{([^}]*)\}', p)
            idlike = [x for x in pathids if re.search(r'id$|^id|key|name|uuid|code', x, re.I)]
            qid = any(isinstance(q, dict) and q.get('in') == 'query' and str(q.get('name', '')).lower().endswith('id') for q in (op.get('parameters') or []))
            princ = bool(h and PRINC.search(h['params'] + h['body'] + h['annotations']))
            own = 'no'
            if idlike or qid:
                if princ and auth in ('yes', 'không rõ'):
                    own = 'yes'
                elif auth == 'yes':
                    own = 'possible'
            state = V in ('POST', 'PUT', 'PATCH', 'DELETE')
            decision, why = 'giữ', []
            nparams = len(op.get('parameters') or []) + len(pathids)
            body_s = re.sub(r'\s+', ' ', h['body'].strip()) if h else ''
            if EXCL_PATH.search(p) or (h and re.search(r'@Hidden\b', h['annotations'])):
                decision = 'loại'
                why.append('health/actuator/metrics/swagger/info/ping')
            elif V == 'GET' and nparams == 0 and auth == 'no' and not op.get('requestBody'):
                decision = 'loại'
                why.append('GET danh sách/không tham số, không yêu cầu auth')
            elif V == 'GET' and h and auth == 'no' and STATIC_BODY.match(body_s):
                decision = 'loại'
                why.append('trả dữ liệu tĩnh/hằng số')
            else:
                if state:
                    why.append('thay đổi trạng thái')
                if auth == 'yes':
                    why.append('yêu cầu auth')
                if allc:
                    why.append('có ràng buộc tham số')
                if own in ('yes', 'possible'):
                    why.append('truy cập resource theo id (ownership: ' + own + ')')
                if not why:
                    if auth == 'không rõ':
                        decision = 'không rõ'
                        why.append('auth không rõ và không có tiêu chí giữ nào khác')
                    else:
                        decision = 'loại'
                        why.append('GET đọc, không auth, không ràng buộc, không ownership')
            sf = []
            if h:
                sf.append(f"controller {h['file']}:{h['line']}-{h['end_line']}")
            else:
                sf.append('controller: không khớp được từ mã nguồn')
            if svc:
                sf.append('service ' + svc)
            if ('.java' in aev or '.kt' in aev) and not (h and aev.startswith(h['file'])):
                sf.append('security ' + aev)
            rows.append(dict(app=name, method=V, path=p, requires_auth=auth, auth_evidence=aev, state_changing='yes' if state else 'no',
                             has_constraints='yes' if allc else 'no', constraints='; '.join(allc[:6]), ownership_check=own,
                             source_files=' | '.join(sf), decision=decision, reason='; '.join(why), operation_id=op.get('operationId', ''),
                             handler=(h['method'] if h else '')))
    print(name, 'ops', sum(1 for r in rows if r['app'] == name), 'không khớp controller:', nmiss, file=sys.stderr)
with open(f'{OUT}/endpoints.csv', 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)
json.dump(rows, open(f'{OUT}/_endpoints.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
