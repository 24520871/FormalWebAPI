"""Sinh modules.csv + summary.md + cập nhật apps.csv (số endpoint/luồng giữ lại). Usage: python -I -X utf8 finalize.py <OUT_DIR>"""
import json, csv, re, sys, collections as C

OUT = sys.argv[1]
apps = json.load(open(f'{OUT}/_apps.json', encoding='utf-8'))
eps = json.load(open(f'{OUT}/_endpoints.json', encoding='utf-8'))
wfs = json.load(open(f'{OUT}/_workflows.json', encoding='utf-8'))
cand = [a for a in apps if a['status'] != 'loại']
modname = {a['app'] for a in cand if a['status'] == 'chỉ lấy module'}


def module_of(e):
    m = re.search(r'controller [^ |]*/([^/ |:]+?)\.(java|kt):', e['source_files'])
    if m:
        return m.group(1)
    segs = [s for s in e['path'].split('/') if s and not re.match(r'^(api|rest|v\d+|\{.*\})$', s, re.I)]
    return '(không khớp controller) /' + '/'.join(segs[:2])


mods = []
for app in sorted(modname):
    L = [e for e in eps if e['app'] == app and e['decision'] == 'giữ']
    g = C.defaultdict(list)
    for e in L:
        g[module_of(e)].append(e)
    for m, es in sorted(g.items(), key=lambda kv: -len(kv[1])):
        mods.append(dict(app=app, module_or_controller=m, kept_endpoints=len(es),
                         auth_yes=sum(1 for e in es if e['requires_auth'] == 'yes'),
                         state_changing=sum(1 for e in es if e['state_changing'] == 'yes'),
                         ownership_yes_or_possible=sum(1 for e in es if e['ownership_check'] != 'no'),
                         example_paths='; '.join(sorted({e['path'] for e in es})[:3])))
with open(f'{OUT}/modules.csv', 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=list(mods[0].keys()))
    w.writeheader()
    w.writerows(mods)

# apps.csv: thêm cột
nk = C.Counter(e['app'] for e in eps if e['decision'] == 'giữ')
nu = C.Counter(e['app'] for e in eps if e['decision'] == 'không rõ')
nw = C.Counter(w['app'] for w in wfs)
cols = ['app', 'license', 'license_verified', 'license_evidence', 'loc', 'endpoints', 'auth', 'status', 'reason',
        'endpoints_kept_tier2', 'endpoints_unclear_tier2', 'workflows_tier3', 'source_dir']
with open(f'{OUT}/apps.csv', 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=cols, extrasaction='ignore')
    w.writeheader()
    for a in apps:
        a = dict(a)
        a['endpoints_kept_tier2'] = nk.get(a['app'], '') if a['status'] != 'loại' else ''
        a['endpoints_unclear_tier2'] = nu.get(a['app'], '') if a['status'] != 'loại' else ''
        a['workflows_tier3'] = nw.get(a['app'], '') if a['status'] != 'loại' else ''
        w.writerow(a)

# summary
total = len(apps)
st = C.Counter(a['status'] for a in apps)
rest = [a for a in apps if a['type'] == 'REST']
d = C.Counter(e['decision'] for e in eps)
unm = C.Counter(e['app'] for e in eps if 'không khớp' in e['source_files'])
authu = C.Counter(e['app'] for e in eps if e['requires_auth'] == 'không rõ')
L = []
A = L.append
A('# Tóm tắt lọc API từ WebFuzzing Dataset (EMB)\n')
A('Nguồn: `WebFuzzing/EMB` (commit 88d8550, 2026-11-18). Số liệu app lấy từ `statistics/data.csv`; license từ README + file LICENSE trong SUT; OpenAPI từ `openapi/`; auth từ OpenAPI, annotation và cấu hình Spring Security trong mã nguồn. Chỉ đọc file, không build/chạy.\n')
A('## Số lượng sau mỗi tầng\n')
A('| Tầng | App | Endpoint | Luồng |\n|---|---|---|---|')
A(f"| Ban đầu (data.csv) | {total} ({len(rest)} REST) | - | - |")
A(f"| Sau Tầng 1 | {len(cand)} (giữ {st['giữ']}, cân nhắc {st['cân nhắc']}, chỉ lấy module {st['chỉ lấy module']}) | {sum(a['endpoints'] for a in cand)} (theo CSV) / {len(eps)} (thao tác trong OpenAPI, không tính HEAD/OPTIONS) | - |")
A(f"| Sau Tầng 2 | {len({e['app'] for e in eps if e['decision'] == 'giữ'})} | giữ {d['giữ']}, loại {d['loại']}, không rõ {d['không rõ']} | - |")
A(f"| Sau Tầng 3 | {len({w['app'] for w in wfs})} app có luồng | - | {len(wfs)} |\n")
A('## Tầng 1: kết quả theo app\n')
A('| app | license | verified | LOC | #ep | trạng thái | ghi chú |\n|---|---|---|---|---|---|---|')
for a in cand:
    A(f"| {a['app']} | {a['license']} | {a['license_verified']} | {a['loc']} | {a['endpoints']} | {a['status']} | {a['reason']} |")
first = C.Counter(a['reason'].split(';')[0].split(' (')[0] for a in apps if a['status'] == 'loại')
A('\nApp bị loại (đếm theo lý do ĐẦU TIÊN được ghi; một app có thể có nhiều lý do, xem `apps.csv`): ' + ', '.join(f'{k}: {v}' for k, v in first.most_common()) + '.\n')
A('## Tầng 2: endpoint theo app\n')
A('| app | tổng | giữ | loại | không rõ | auth yes | auth no | auth không rõ | không khớp controller |\n|---|---|---|---|---|---|---|---|---|')
for a in cand:
    E = [e for e in eps if e['app'] == a['app']]
    dd = C.Counter(e['decision'] for e in E)
    au = C.Counter(e['requires_auth'] for e in E)
    A(f"| {a['app']} | {len(E)} | {dd['giữ']} | {dd['loại']} | {dd['không rõ']} | {au['yes']} | {au['no']} | {au['không rõ']} | {unm.get(a['app'], 0)} |")
A('\n## Tầng 3: luồng\n')
A('| app | số luồng | loại luồng |\n|---|---|---|')
for app in sorted({w['app'] for w in wfs}):
    k = C.Counter(w['kind'] for w in wfs if w['app'] == app)
    A(f"| {app} | {nw[app]} | {', '.join(f'{x}:{n}' for x, n in k.items())} |")
wt = C.Counter(w['workflow_translatable'] for w in wfs)
A(f"\nDịch được theo luồng (từ Tầng 2b; yes nếu mọi bước yes, khó nếu có bước khó, không rõ nếu có bước không rõ): yes {wt['yes']}, khó {wt['khó']}, no {wt['no']}, không rõ {wt['không rõ']}. Luồng yes theo app: " + ', '.join(f"{k} {v}" for k, v in C.Counter(w['app'] for w in wfs if w['workflow_translatable'] == 'yes').most_common()) + '. `slice_loc_sum_upper_bound` là tổng slice các bước (các bước dùng chung code nên là cận trên).')
A('\n## App > 40.000 LOC: chỉ lấy module\n')
A('Danh sách controller/module có thể cắt riêng (kèm số endpoint giữ lại) nằm ở `modules.csv`. Ứng viên module độc lập gợi ý:')
for app in sorted(modname):
    top = [m for m in mods if m['app'] == app][:6]
    A(f"- **{app}**: " + ', '.join(f"{m['module_or_controller']} ({m['kept_endpoints']})" for m in top))
A('\n## Các trường hợp không chắc chắn (cần người xác nhận)\n')
A('1. **Auth suy luận từ nhiều nguồn, không phải chạy thật.** Thứ tự ưu tiên: annotation trên method/class (`@Unprotected`, `@Protected*`, `@PreAuthorize`, `@Permissions`, `@Auth`, `@PermitAll`) → `@PreAuthorize` ở lớp service (jasper) → `security` trong OpenAPI → luật cấu hình security của từng app (đã đọc tay, file:dòng ghi ở cột `auth_evidence`). Luật Ant-pattern được tái hiện bằng regex đơn giản, có thể lệch ở case đặc biệt (thứ tự matcher, path con, context path).')
A(f"2. **`requires_auth = không rõ`**: {sum(authu.values())} endpoint ({', '.join(f'{k} {v}' for k, v in authu.most_common())}). Gồm gravitee (không có `@Permissions` trên method khớp được), familie-ba-sak (không có annotation), market (cấu hình chỉ khai báo `/customer**`), quartz-manager/tiltaks/komga 1 endpoint. Không đoán; ghi `không rõ`. Endpoint `không rõ` mà không có tiêu chí giữ nào khác đã được gán `decision = không rõ` (không tính vào giữ hoặc loại).")
A('3. **Cấu hình có điều kiện**: microcks chỉ bật auth khi `keycloak.enabled=true` (SecurityConfiguration.java:80-102); ocvn có thể tắt bảo vệ `/api/**` lúc runtime qua `SecurityUtil.getDisabledApiSecurity` và có danh sách `allowedApiEndpoints.properties` được bỏ qua auth; jasper cho `permitAll` ở filter-chain, quyền thực nằm ở `@PreAuthorize` lớp service. Cột `requires_auth` phản ánh cấu hình mặc định đọc được trong mã.')
A('4. **Khớp OpenAPI ↔ controller là heuristic** (verb + path chuẩn hóa, hậu tố, operationId). Số endpoint không khớp ở bảng Tầng 2; lớn nhất ở gravitee (sub-resource JAX-RS lồng nhau), traccar (CRUD kế thừa từ `BaseObjectResource`), flight-search-api/proxyprint (phần lớn là `/actuator`, đã loại). Các dòng này có `source_files = controller: không khớp được từ mã nguồn`; quyết định giữ/loại vẫn dựa trên OpenAPI.')
A('5. **`has_constraints`** lấy từ OpenAPI (required query/header/body, min/max/pattern/enum…) và annotation validation / `throw BadRequest…` trong controller. `ownership_check`: `yes` = có id trong path/query và controller dùng thông tin người dùng hiện tại (Principal/Auth/userId…); `possible` = có id + yêu cầu auth nhưng kiểm tra quyền sở hữu (nếu có) nằm ở lớp service/ngoài controller, chưa đọc từng service; `no` = không có dấu hiệu. Đây là dấu hiệu để duyệt, chưa phải kết luận BOLA.')
A('6. **Loại endpoint "tĩnh/hằng số"** chỉ bắt mẫu `return <literal/hằng>` đơn giản trong controller; có thể sót.')
A('7. **Giấy phép**: scout-api và blogapi: scout-api không có file LICENSE/pom trong bản vendored, license MIT chỉ theo README/CSV → `cân nhắc`. blogapi (AGPL), webgoat (GPL) → `cân nhắc` copyleft (đã xác nhận bằng file LICENSE). Cần kiểm tra thêm với repo gốc nếu muốn công bố lại.')
A('8. **Tầng 3 là gợi ý theo cấu trúc REST** (POST collection → `{id}` → PUT/PATCH/DELETE, hành động con `/{id}/<verb>`, đăng nhập → endpoint cần auth). Nguồn của `id` lấy từ response OpenAPI của POST; nhiều app không khai báo (`không rõ`). Luồng của gravitee bị cắt tối đa 30/150. Không ghép được luồng tự động cho: commafeed (API kiểu RPC `/rest/<obj>/<verb>`), ocvn (chủ yếu đọc thống kê), market, webgoat (1 luồng, endpoint bài lab). Bất biến là mẫu gợi ý (401, 404 sau DELETE, owner-only, ràng buộc payload…), cần người xác nhận với mã nguồn trước khi đưa vào spec.')
A('9. **OpenAPI của EMB do công cụ sinh tự động** và có thể thiếu endpoint thật (ví dụ blogapi không có `/api/auth/signin` trong OpenAPI dù có trong `SecutiryConfig`). Chỉ phân tích endpoint có trong OpenAPI.')
A('\n## File đầu ra\n')
A('- `apps.csv`, `endpoints.csv`, `workflows.csv`, `modules.csv`, `summary.md`; JSON trung gian `_apps.json`, `_endpoints.json`, `_workflows.json`.')
A('- Script tái lập: `scripts/tier1.py` → `tier2.py` → `tier3.py` → `finalize.py` (đều dùng `python -I -X utf8 <script> <EMB_DIR> <OUT_DIR>`; `finalize.py` chỉ nhận `<OUT_DIR>`). `scan_sources.py` là module quét controller.')
import statistics as ST
K = [e for e in eps if e['decision'] == 'giữ' and e.get('translatable')]
if K:
    A('\n## Tầng 2b: khả năng dịch sang Lean\n')
    A('Phân tích tĩnh bằng regex (`scripts/tier2b.py`), không build/chạy. Lát cắt = handler + lời gọi bắc cầu trong code của app (method-level cho service/util/repository; cả file cho DTO/entity/enum/constant và security config áp lên endpoint), đếm dòng không trống/không comment. `slice_loc` có thể bị chặn: nếu vượt 5000 thì dừng mở rộng và giá trị là cận dưới (ghi ở `ghi_chu`).\n')
    tc = C.Counter(e['translatable'] for e in K)
    A(f"Tổng {len(K)} endpoint đã giữ: yes {tc['yes']}, khó {tc['khó']}, no {tc['no']}, không rõ {tc['không rõ']} (không rõ = không khớp được handler trong mã nguồn, **không** tự quy thành \"no\").\n")
    A('### Theo language / framework\n')
    A('| language | framework | yes | khó | no | không rõ | tổng |\n|---|---|---|---|---|---|---|')
    g = C.defaultdict(C.Counter)
    for e in K:
        g[(e['language'].replace(' (suy ra theo app)', ''), e['framework'])][e['translatable']] += 1
    for (lg, fw), c in sorted(g.items()):
        A(f"| {lg} | {fw} | {c['yes']} | {c['khó']} | {c['no']} | {c['không rõ']} | {sum(c.values())} |")
    A('\n### Theo app\n')
    A('| app | framework (đa số) | yes | khó | no | không rõ | has_tests=yes | runnable |\n|---|---|---|---|---|---|---|---|')
    for a in cand:
        E = [e for e in K if e['app'] == a['app']]
        if not E:
            continue
        c = C.Counter(e['translatable'] for e in E)
        fw = C.Counter(e['framework'] for e in E).most_common(1)[0][0]
        A(f"| {a['app']} | {fw} | {c['yes']} | {c['khó']} | {c['no']} | {c['không rõ']} | {sum(1 for e in E if e['has_tests'] == 'yes')} | {E[0]['runnable']} |")
    A('\n### Phân bố slice_loc theo language (chỉ endpoint khớp được handler)\n')
    A('| language | n | min | trung vị | max | n vượt 1500 |\n|---|---|---|---|---|---|')
    for lg in sorted({e['language'] for e in K if e['slice_loc'] != '' and 'suy ra' not in e['language']}):
        v = [e['slice_loc'] for e in K if e['language'] == lg and e['slice_loc'] != '']
        A(f"| {lg} | {len(v)} | {min(v)} | {int(ST.median(v))} | {max(v)} | {sum(1 for x in v if x > 1500)} |")
    A('\n### Lý do "khó" phổ biến nhất\n')
    hr = C.Counter()
    for e in K:
        for h in e['hard_reasons'].split(' ; '):
            h = h.split(' [')[0].strip()
            if h and not h.startswith('không khớp được handler'):
                hr[re.sub(r'\(slice_loc=.*\)', '', h).strip()] += 1
    for k, v in hr.most_common(10):
        A(f'- {k}: {v} endpoint')
    over = [e for e in K if e['slice_loc'] != '' and e['slice_loc'] > 1500]
    with open(f'{OUT}/slice_over_1500.csv', 'w', newline='', encoding='utf-8-sig') as f:
        w2 = csv.writer(f)
        w2.writerow(['app', 'method', 'path', 'language', 'slice_loc', 'cận_dưới(đã chặn ở 5000)'])
        for e in sorted(over, key=lambda x: -x['slice_loc']):
            w2.writerow([e['app'], e['method'], e['path'], e['language'], e['slice_loc'], 'yes' if 'dừng mở rộng' in e['ghi_chu'] else 'no'])
    oc = C.Counter(e['app'] for e in over)
    A(f"\n### Endpoint vượt ngưỡng 1500 dòng\n\n{len(over)} endpoint (xếp \"khó\", không bị loại). Danh sách đầy đủ ở `slice_over_1500.csv`. Theo app: " + ', '.join(f'{k} {v}' for k, v in oc.most_common()) + '. Phần lớn slice lớn do kéo theo mô hình dữ liệu (entity/DTO) tham chiếu bắc cầu tới độ sâu 2, không chỉ logic nghiệp vụ.')
    A('\n### Ghi chú về ngôn ngữ ít "yes"\n')
    for lg in sorted({e['language'].replace(' (suy ra theo app)', '') for e in K}):
        n = sum(1 for e in K if e['language'].replace(' (suy ra theo app)', '') == lg and e['translatable'] == 'yes')
        if n < 10:
            A(f'- {lg}: chỉ {n} endpoint "yes" (< 10), giữ nguyên, không loại.')
    A(f"\nRunnable: cả {len({e['app'] for e in K})} app đều có `dockerfiles/<app>.dockerfile` + `<app>.yaml` trong EMB. has_tests: dò bằng tên controller/handler, service.method hoặc path literal trong test của app (cột `test_files` ghi kiểu khớp); là heuristic, chưa mở từng test để xác nhận.")
    A('\n### Hạn chế cần biết (không đoán)\n')
    A('- Tiêu chí 2–3 (logic nằm trong app, truy cập dữ liệu CRUD đơn giản) chỉ kiểm bằng regex lên lát cắt, chưa duyệt tay. "yes" nghĩa là không thấy dấu hiệu khó trong danh sách đã cho, không phải đã xác nhận dịch được.')
    A('- Lát cắt là xấp xỉ tĩnh: không theo receiver dạng chuỗi `a.b().c()`, không theo reflection, tối đa 6 implementation cho một interface; DI/bean qua tên chỉ xử lý được `@PreAuthorize("@bean.method(..)")`. Có thể thiếu hoặc thừa file.')
    A('- Endpoint không khớp được handler (chủ yếu gravitee sub-resource, traccar CRUD kế thừa) ghi "không rõ", `slice_loc` rỗng.')
    A('- `auth_location`: `annotation` (annotation trên method/class hoặc service), `framework_config` (chỉ cấu hình security; file config và các lớp *Filter/*Provider tìm thấy được tính vào lát cắt), `none`, `+code` khi controller có dấu hiệu dùng người dùng hiện tại; `không rõ (chỉ thấy trong OpenAPI)` khi chỉ OpenAPI nói có auth.')
open(f'{OUT}/summary.md', 'w', encoding='utf-8').write('\n'.join(L) + '\n')
print('\n'.join(L)[:3000])
