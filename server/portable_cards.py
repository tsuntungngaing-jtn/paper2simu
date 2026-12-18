"""Portable curated evidence. Keep an exact version boundary."""
import json,re
from pathlib import Path

RULES = {
'PC9K1':'darcy|fanning|摩擦因子|摩阻系数|friction factor',
'PC9K2':'测压|取压|压降|压损|pressure drop|pressure loss|pressure tap|sampling plane',
'PC9K3':'歧管|集管|manifold|flow distribution|maldistribution',
'PC9K4':'混合杯|bulk temperature|mixing cup|mixing-cup|流量加权温度',
'Kand':'微通道压降|microchannel pressure drop',
'Idel':'三通局阻|wye junction|分合流',
'London':'矩形通道|矩形管|rectangular duct|poiseuille',
'Roy':'解验证|solution verification|数值误差',
'Theory178':'y+|wall function|近壁处理',
'Theory205':'energy equation|能量方程',
'Theory1017':'mass-weighted average|质量加权平均',
'Command537':'report/fluxes','Command542':'report/surface-integrals',
'242_reports_task_page':'flux reports|通量报告','242_reporting_sec_monitoring_solution':'report definitions|报告定义',
}
def route(question):
    s=question.casefold()
    versions=set(re.findall(r'(?<!\d)(?:2\d|6)\.\d(?!\d)',s))
    versions.update(y+'.'+r for y,r in re.findall(r'20(\d\d)\s*r([12])',s))
    if 'flux_1_child' in s or 'zone_names' in s:
        if len(versions)!=1 or 'comsol' in s: return []
        return {'23.1':['settings_231'],'24.2':['settings_242']}.get(next(iter(versions)),[])
    ids=[k for k,v in RULES.items() if any(x in s for x in v.split('|'))]
    if 'comsol' in s:
        if not versions and ('selection' in s or '选区' in s):return None
        if len(versions)!=1 or not versions <= {'6.1','6.3'}:return []
        return ['COM'+next(iter(versions)).replace('.','')+str(i) for i,x in enumerate(['压力点','热入口','全耦合','表面积分']) if x in s] or None
    if 'fluent' in s and not versions:return []
    allowed=[]
    for k in ids:
        v='21.2' if k.startswith('Theory') else '25.2' if k.startswith('Command') else '24.2' if k.startswith('242') else None
        if (v and (versions=={v} or not versions and 'fluent' not in s)) or (not v and 'fluent' not in s):allowed.append(k)
    return sorted(allowed,key=lambda k:k.startswith('PC9')) if ids or 'fluent' in s else None

def curated(question):
    keys=route(question)
    if keys is None:return None
    folder=Path(__file__).resolve().parents[1]/'agent-knowledge/packs/PortableCFD'
    g=json.loads((folder/'knowledge-graph.json').read_text(encoding='utf8'))
    sources={s['id']:s for s in json.loads((folder/'source-index.json').read_text(encoding='utf8'))['sources']}
    result=[]
    for k in keys:
        e=next(x for x in g['evidence'] if x['id']==k+'E')
        source=sources[e['source_id']]
        if source not in g['sources'] or e['status']=='blocked':continue
        result.append(dict(e,pack=folder.name,book=source['title'],source_sha256=source['sha256'],relation='direct',path=[],use='review_only'))
    return result
