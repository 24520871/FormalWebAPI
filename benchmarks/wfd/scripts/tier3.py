"""Tầng 3: ghép luồng nhiều bước từ endpoints đã giữ (cấu trúc REST + OpenAPI). Chỉ đọc file.
Usage: python -I -X utf8 tier3.py <EMB_DIR> <OUT_DIR>"""
import json, re, sys, csv, collections

EMB, OUT = sys.argv[1], sys.argv[2]
rows = json.load(open(f'{OUT}/_endpoints.json', encoding='utf-8'))
CAP = {'gravitee': 30}          # app rất lớn: chỉ lấy tối đa N luồng
DEFAULT_CAP = 25
LOGIN_RX = re.compile(r'(login|signin|sign-in|authenticate|/token|/auth/?$|/authentication|accesstoken|/session$)', re.I)
REG_RX = re.compile(r'(register|signup|sign-up|/users?$|/customers?$|/accounts?$)', re.I)
ID_FIELD = re.compile(r'^(id|uuid|key|.*Id|.*_id|.*ID)$')


def resolve(d, node, depth=0):
    if not isinstance(node, dict) or depth > 4:
        return node
    if '$ref' in node:
        cur = d
        for part in node['$ref'].lstrip('#/').split('/'):
            cur = cur.get(part, {}) if isinstance(cur, dict) else {}
        return resolve(d, cur, depth + 1)
    return node


def id_source(oas, path):
    """Trả về mô tả nguồn id của POST ở path: field trong response hoặc Location, hoặc 'không rõ'."""
    op = (oas.get('paths', {}).get(path) or {}).get('post') or {}
    out = []
    for code, rsp in (op.get('responses') or {}).items():
        if not str(code).startswith('2'):
            continue
        rsp = resolve(oas, rsp)
        if 'Location' in (rsp.get('headers') or {}):
            out.append(f'header Location ({code})')
        sch = rsp.get('schema')
        for mt in (rsp.get('content') or {}).values():
            sch = mt.get('schema') or sch
        sch = resolve(oas, sch or {})
        if sch.get('type') == 'array':
            continue
        props = (resolve(oas, sch.get('items') or sch) or {}).get('properties') or {}
        f = [k for k in props if ID_FIELD.match(k)]
        if f:
            out.append(f"response {code} field '{f[0]}'")
    return '; '.join(out) or 'không rõ (response POST không khai báo id/Location trong OpenAPI)'


def wf_props(steps, by):
    props = []
    if any(by[s]['requires_auth'] == 'yes' for s in steps):
        props.append('không có/sai token -> 401')
    if any(by[s]['ownership_check'] in ('yes', 'possible') for s in steps):
        props.append('chỉ chủ sở hữu (hoặc vai trò phù hợp) mới sửa/xóa được; user khác nhận 403/404 (BOLA)')
    if any(by[s]['method'] == 'DELETE' for s in steps):
        props.append('sau DELETE thì GET cùng id -> 404; DELETE lần hai không thành công như lần đầu')
    if any(by[s]['method'] in ('PUT', 'PATCH') for s in steps):
        props.append('PUT/PATCH chỉ đổi resource có id đó; các resource khác không đổi')
    cs = [by[s]['constraints'] for s in steps if by[s]['constraints'] and by[s]['method'] in ('POST', 'PUT', 'PATCH')]
    if cs:
        props.append('payload vi phạm ràng buộc (' + cs[0][:80] + ') -> 400/422, trạng thái không đổi')
    if any(by[s]['method'] == 'GET' for s in steps):
        props.append('GET không làm đổi trạng thái')
    props.append('id không tồn tại -> 404')
    return props


def wf_tr(es):
    t = [e['translatable'] for e in es]
    if any(x == 'no' for x in t):
        return 'no'
    if any(x == 'không rõ' for x in t):
        return 'không rõ'
    if any(x == 'khó' for x in t):
        return 'khó'
    return 'yes'


def srcs(steps, by):
    seen = []
    for s in steps:
        for part in by[s]['source_files'].split(' | '):
            if part not in seen and 'không khớp' not in part:
                seen.append(part)
    return ' | '.join(seen) or 'không xác định (không khớp được controller)'


out = []
apps = sorted({r['app'] for r in rows})
OASC = {}
for app in apps:
    oas = json.load(open(f'{EMB}/openapi/{app}.json', encoding='utf-8'))
    kept = [r for r in rows if r['app'] == app and r['decision'] == 'giữ']
    key = lambda r: f"{r['method']} {r['path']}"
    by = {key(r): r for r in kept}
    colls = collections.defaultdict(dict)
    for r in kept:
        m = re.match(r'^(.*?)/\{[^}/]+\}$', r['path'])
        if m:
            colls[m.group(1)].setdefault('item', {})[r['method']] = r
        elif not r['path'].endswith('}'):
            colls[r['path']].setdefault('coll', {})[r['method']] = r
        m2 = re.match(r'^(.*?)/\{[^}/]+\}/([A-Za-z][\w-]*)$', r['path'])
        if m2 and r['method'] in ('POST', 'PUT', 'PATCH'):
            colls[m2.group(1)].setdefault('actions', []).append(r)
    wfs = []
    # (1) luồng đăng nhập
    logins = [r for r in kept if r['method'] == 'POST' and '{' not in r['path'] and LOGIN_RX.search(r['path'])]
    prot = [r for r in kept if r['requires_auth'] == 'yes' and r['method'] == 'GET' and '{' not in r['path']]
    if logins and prot:
        lg, pr = logins[0], prot[0]
        steps = [key(lg), key(pr)]
        wfs.append(dict(kind='auth', steps=steps, data='token/session từ response ' + key(lg) + ' -> header Authorization của bước 2',
                        props=['không đăng nhập -> 401', 'đăng nhập sai thông tin -> 401/403, không cấp token', 'token hợp lệ -> bước 2 thành công']))
    # (2) vòng đời CRUD
    for c, d in sorted(colls.items()):
        coll, item = d.get('coll', {}), d.get('item', {})
        if 'POST' in coll and item and any(m in item for m in ('GET', 'PUT', 'PATCH', 'DELETE')):
            steps = []
            lg = logins[0] if logins and any(coll[m]['requires_auth'] == 'yes' for m in coll) or (logins and any(i['requires_auth'] == 'yes' for i in item.values())) else None
            if lg and key(lg) != key(coll['POST']):
                steps.append(key(lg))
            steps.append(key(coll['POST']))
            for m in ('GET', 'PUT', 'PATCH', 'DELETE'):
                if m in item:
                    steps.append(key(item[m]))
            if 'DELETE' in item and 'GET' in item:
                steps.append(key(item['GET']) + '  [sau DELETE, kỳ vọng 404]')
            clean = [s.split('  [')[0] for s in steps]
            data = [f"id: {id_source(oas, coll['POST']['path'])} -> path param của các bước sau"]
            if lg and clean[0] == key(lg):
                data.insert(0, 'token từ bước đăng nhập -> header các bước sau')
            if not (lg and clean[0] == key(lg)) and any(by[x]['requires_auth'] == 'yes' for x in clean):
                data.insert(0, 'token: nguồn không rõ (không có endpoint đăng nhập trong OpenAPI của app)')
            wfs.append(dict(kind='crud', steps=steps, data='; '.join(data), props=wf_props(clean, by)))
        # (3) chuyển trạng thái
        for a in d.get('actions', [])[:3]:
            if 'POST' in coll and item:
                base = key(coll['POST'])
                steps = [base, key(a)] + ([key(item['GET'])] if 'GET' in item else [])
                clean = [s for s in steps]
                wfs.append(dict(kind='transition', steps=steps,
                                data=f"id: {id_source(oas, coll['POST']['path'])} -> path param của bước 2" + ('/3' if 'GET' in item else ''),
                                props=wf_props(clean, by) + ['hành động chỉ hợp lệ ở trạng thái cho phép; sai trạng thái -> 409/400 và không đổi dữ liệu']))
    cap = CAP.get(app, DEFAULT_CAP)
    for i, w in enumerate(wfs[:cap], 1):
        clean = [s.split('  [')[0] for s in w['steps']]
        out.append(dict(app=app, workflow_id=f'{app}-wf{i:02d}', kind=w['kind'], steps=' -> '.join(w['steps']), data_passed=w['data'],
                        suggested_properties=' ; '.join(w['props']), source_files=srcs(clean, by),
                        step_translatable=' / '.join(by[x]['translatable'] for x in clean if x in by),
                        workflow_translatable=wf_tr([by[x] for x in clean if x in by]),
                        slice_loc_sum_upper_bound=sum(by[x]['slice_loc'] for x in clean if x in by and by[x]['slice_loc'] != ''),
                        has_tests_all=('yes' if all(by[x]['has_tests'] == 'yes' for x in clean if x in by) else 'no/một phần'),
                        language_framework=' ; '.join(sorted({by[x]['language'].split(' (')[0] + '/' + by[x]['framework'] for x in clean if x in by})),
                        confidence='gợi ý từ cấu trúc REST/OpenAPI; cần người xác nhận luồng dữ liệu và bất biến'))
    print(app, 'workflows:', len(wfs), '->', min(len(wfs), cap), file=sys.stderr)
with open(f'{OUT}/workflows.csv', 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
    w.writeheader()
    w.writerows(out)
json.dump(out, open(f'{OUT}/_workflows.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
