"""Tầng 1: lọc app từ WFD/EMB. Chỉ đọc file. Usage: python -I tier1.py <EMB_DIR> <OUT_DIR>"""
import csv, re, sys, os, glob, json
EMB, OUT = sys.argv[1], sys.argv[2]

def rd(p):
    try:
        return open(p, encoding='utf-8', errors='replace').read()
    except Exception:
        return ''

# --- data.csv
rows = list(csv.DictReader(open(f'{EMB}/statistics/data.csv', encoding='utf-8')))
# --- README: path + license
readme = rd(f'{EMB}/README.md')
paths = {}
for m in re.finditer(r'\* \*\*(.+?)\*\*\s*(?:\((.+?)\))?,\s*\[(jdk_[^\]]+)\]', readme):
    paths[m.group(3).rstrip('/').split('/')[-1]] = (m.group(3), m.group(2) or 'not-known')
# also section-based path scan (names differ, e.g. rest-news -> news)
def find_dir(name):
    c = glob.glob(f'{EMB}/jdk_*/cs/rest*/{name}') + glob.glob(f'{EMB}/jdk_*/cs/rest*/*/{name}')
    if not c and name.startswith('rest-'):
        c = glob.glob(f'{EMB}/jdk_*/cs/rest*/*/{name[5:]}')
    return c[0] if c else None

SIG = [('AGPL', r'GNU AFFERO GENERAL PUBLIC LICENSE'), ('LGPL', r'GNU LESSER GENERAL PUBLIC LICENSE'),
       ('GPL', r'GNU GENERAL PUBLIC LICENSE'), ('MPL', r'Mozilla Public License'),
       ('Apache-2.0', r'Apache License\s+Version 2\.0|Licensed under the Apache License'),
       ('MIT', r'Permission is hereby granted, free of charge'), ('EUPL', r'European Union Public Licen[cs]e'),
       ('Confluent', r'Confluent Community License')]
def detect(text):
    for n, rx in SIG:
        if re.search(rx, text, re.I): return n
    return None
def verify(d):
    """return (detected, evidence)"""
    for pat in ['LICENSE*', 'LICENCE*', 'COPYING*', '*/LICENSE*']:
        for f in glob.glob(f'{d}/{pat}'):
            t = rd(f)[:20000]
            k = detect(t)
            if k: return k, os.path.relpath(f, EMB).replace(chr(92),'/')
    pom = rd(f'{d}/pom.xml')
    m = re.search(r'<licenses>.*?<name>(.*?)</name>', pom, re.S)
    if m: return 'pom:' + m.group(1).strip(), os.path.relpath(f'{d}/pom.xml', EMB).replace(chr(92),'/')
    return None, ''

def norm(l):
    l = (l or '').upper()
    if 'AGPL' in l: return 'AGPL'
    if 'LGPL' in l: return 'LGPL'
    if 'GPL' in l: return 'GPL'
    if 'MIT' in l: return 'MIT'
    if 'APACHE' in l: return 'Apache-2.0'
    if 'MPL' in l or 'MOZILLA' in l: return 'MPL'
    if l in ('UNDEFINED', '', 'NOT-KNOWN'): return 'Not known'
    return l.title()

auth_files = {os.path.basename(f)[:-len('-auth.yaml')] for f in glob.glob(f'{EMB}/auth/*-auth.yaml')}
out = []
for r in rows:
    name = r['NAME']
    d = find_dir(name)
    loc, ep = int(r['LOCS']), int(r['ENDPOINTS'])
    auth = r['AUTHENTICATION'] == 'TRUE' or name in auth_files
    lic_csv = norm(r['LICENSE'])
    det, ev = verify(d) if d else (None, '')
    det_n = norm(det.replace('pom:','')) if det else None
    verified = 'yes' if det_n and det_n == lic_csv else ('no' if not det else 'conflict')
    reasons, status = [], 'giữ'
    artificial = name in ('rest-ncs', 'rest-scs') or (d and '/artificial/' in d.replace(chr(92),'/'))
    if r['TYPE'] != 'REST': status = 'loại'; reasons.append(f"không phải REST ({r['TYPE']})")
    if artificial: status = 'loại'; reasons.append('app nhân tạo')
    if r['EMB'] == 'FALSE': status = 'loại'; reasons.append('không có mã nguồn công khai (proprietary)')
    # license
    eff = det_n or lic_csv
    if status != 'loại':
        if eff in ('MIT', 'Apache-2.0', 'MPL'): pass
        elif eff in ('GPL', 'AGPL', 'LGPL'): status = 'cân nhắc'; reasons.append(f'license copyleft {eff}')
        else: status = 'loại'; reasons.append(f'license {eff} / không rõ')
        if verified == 'no' and status != 'loại':
            status = 'cân nhắc'; reasons.append('license chỉ theo README/CSV, không tìm thấy file LICENSE trong SUT')
        if verified == 'conflict': reasons.append(f'LICENSE file ({det}) khác CSV ({lic_csv})')
    if status != 'loại':
        if not auth: status = 'loại'; reasons.append('không có authentication')
        if ep < 7: status = 'loại'; reasons.append(f'endpoint {ep} < 7')
        if loc < 1500: status = 'loại'; reasons.append(f'LOC {loc} < 1500')
    if status != 'loại' and loc > 40000:
        status = 'chỉ lấy module' if status == 'giữ' else status
        reasons.append(f'LOC {loc} > 40000: chỉ lấy module')
    out.append(dict(app=name, license=lic_csv, license_verified=verified, license_evidence=ev, loc=loc, endpoints=ep,
                    auth='yes' if auth else 'no', type=r['TYPE'], source_dir=(os.path.relpath(d, EMB).replace(chr(92),'/') if d else ''),
                    status=status, reason='; '.join(reasons) or 'đạt tất cả tiêu chí'))
os.makedirs(OUT, exist_ok=True)
with open(f'{OUT}/apps.csv', 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=list(out[0].keys())); w.writeheader(); w.writerows(out)
json.dump(out, open(f'{OUT}/_apps.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
for o in out:
    if o['status'] != 'loại': print(o['app'], o['license'], o['license_verified'], o['loc'], o['endpoints'], o['status'], '|', o['reason'])
print(len(out), sum(o['status']!='loại' for o in out))
