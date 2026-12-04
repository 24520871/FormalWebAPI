import json, sys, glob, os
EMB='D:/abcdefgh/Research/githubdemo/EMB'
apps=[a for a in json.load(open('_apps.json',encoding='utf-8')) if a['status']!='loại']
for a in apps:
    f=(glob.glob(f"{EMB}/openapi/{a['app']}.json")+glob.glob(f"{EMB}/openapi/{a['app']}.yaml"))
    if not f: print(a['app'],'NO OAS'); continue
    t=open(f[0],encoding='utf-8').read()
    d=json.loads(t)
    ops=[(m,p,o) for p,v in d.get('paths',{}).items() for m,o in v.items() if m in('get','post','put','patch','delete','head','options')]
    sec=sum(1 for _,_,o in ops if o.get('security'))
    print(a['app'],os.path.basename(f[0]),'ops',len(ops),'op-security',sec,'global-sec',bool(d.get('security')),'schemes',list((d.get('components',{}).get('securitySchemes') or d.get('securityDefinitions') or {}).keys()))
