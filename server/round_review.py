"""Deterministic evidence brief for a bounded research agent. No execution authority."""
from decimal import Decimal, InvalidOperation
import re
from .science_inputs import lookup

# Name, aliases, domain, search, competing explanation, discriminating test.
TOPICS = (
 ('pressure',r'pressure drop|static pressure|pressure loss|delta_p|压降|压损|测压','flow','pressure drop 测压截面','取压区间或动压基准不同','固定网格与工况，在相同两面重算静压差并分离局阻'),
 ('friction',r'friction|摩擦因子|fanning|darcy','flow','Darcy Fanning','摩擦因子定义混用','同一速度、直径与沿程压降分别复算两种定义'),
 ('split',r'manifold|maldistribution|分流|歧管','flow','manifold 歧管分流','支路阻力与分配假设不符','核逐口有符号通量及各支路两端压力'),
 ('thermal',r'bulk|mixing|temperature|温度|温差|delta_t|热阻|thermal resistance','thermal','bulk temperature 混合杯温度','温度采样位置或加权方式不一致','按原文重建壁温、截面和进出口权重，分开处理回流；非内流排除此卡'),
 ('energy',r'energy|heat flux|热流|能量','thermal','能量守恒','控制体漏项或界面重复计热','统一方向、单位与时间窗，复核储能、源项、功和边界通量'),
 ('nu',r'nusselt|努塞尔|\bnu\b','thermal','Nusselt number','换热面积、热边界或参考温差不一致','复算局部与平均定义，检查发展段和特征长度'),
 ('grid',r'mesh|grid|网格|discretization','numerics','solution verification','数值离散误差尚未分离','同工况分别核网格、时间步与迭代敏感性'),
)
def delta(s):
    try:
        a,b=Decimal(str(s['actual'])),Decimal(str(s['reference']))
        if a.is_finite() and b.is_finite():return a-b
    except (KeyError,InvalidOperation,ValueError,TypeError):pass
    return None

def brief(root,doc,trial,previous=None):
    checks=[]
    for name,s in sorted((trial.get('scores') or {}).items()):
        if not isinstance(s,dict):continue
        d=delta(s)
        old=((previous or {}).get('scores') or {}).get(name,{})
        same=all(old.get(k)==s.get(k) for k in ('reference','unit','definition','source'))
        before=delta(old) if same else None
        gap=abs(d)-abs(before) if d is not None and before is not None else None
        try: ratio=abs(d/Decimal(str(s['reference']))) if d is not None and Decimal(str(s['reference'])) else None
        except ArithmeticError:ratio=None
        checks.append(dict(metric=name,status=s.get('status'),unit=s.get('unit'),signed=str(d) if d is not None else None,
            change_in_abs_gap=str(gap) if gap is not None else None,relative=str(ratio) if ratio is not None else None,
            definition=s.get('definition'),source=s.get('source')))
    invalid=bool(trial.get('diagnosis') or trial.get('failure') or trial.get('decision') in ('INVALID','HOLD','SUPERSEDED'))
    missing=not checks or any(c['signed'] is None or not c['unit'] or not c['definition'] or not c['source'] for c in checks)
    failed=[c for c in checks if c['status']!='PASS']
    focus=max(failed or checks,key=lambda c:Decimal(c['relative'] or '-1'),default={})
    text=str(focus.get('metric',''))+' '+str(focus.get('definition') or '')
    matched=next((t for t in TOPICS if re.search(t[1],text,re.I)),None)
    _,_,domain,query,cause,test=matched or ('other','','metric',text.strip()[:480] or 'missing measurement','指标表达式或量纲需核对','回到原文定义与原生读回，独立复算；没有依据时不调参')
    if invalid:
        cause='原生或物理核验异常';test='先查异常凭证和当前作业状态，禁止靠调参掩盖异常'
        diagnoses=trial.get('diagnosis') or []
        if diagnoses and diagnoses[0].get('domain')=='thermal':query,domain='能量守恒','thermal'
    result=lookup(root,doc,query,domain,4)
    refs=[{k:h.get(k) for k in ('id','book','locator','source_sha256','summary','status')} for h in result['hits'][:3]]
    mode=('REVIEW_NATIVE' if invalid else 'REVIEW_INPUT' if missing else 'VERIFY' if not failed
          else 'REVIEW_SOURCE' if not matched or not refs else 'TEST_HYPOTHESIS')
    verification=trial.get('verification') or {}
    if verification.get('gaps') and not invalid:
        mode='REVIEW_NUMERICS'
        cause=verification['gaps'][0]
        test=verification['next_action']
    return dict(asset=trial.get('asset'),mode=mode,focus=focus.get('metric'),checks=checks,query=query,domain=domain,
                **({'verification':verification['status'],'gaps':verification['gaps']} if verification else {}),
                references=refs,hypothesis=cause,test=test,alternative='若重算吻合则排除此解释，复核边界条件和数值误差',
                previous_asset=(previous or {}).get('asset'),warnings=result.get('warnings',[]))

def annotate(root,doc,history):
    for i,t in enumerate(history):
        if 'review' not in t:
            t['review']=brief(root,doc,t,history[i-1] if i else None)
        if i:
            prev=history[i-1]
            changed=sorted(k for k in set(prev.get('point',{}))|set(t.get('point',{}))
                           if prev.get('point',{}).get(k)!=t.get('point',{}).get(k))
            t['review']['changed']=changed
            t['review']['prior_test']=prev['review']['test']
            t['review']['attribution']='多因素变化，不能单因归因' if len(changed)>1 else '仅记录关联，因果待核'
    return history[-1]['review'] if history else None

def baseline(root,doc,report,native,events,findings,folder):
    """Export only a terminal first observation, never submit work."""
    import json,hashlib
    from pathlib import Path
    from scripts.round_pdf import render
    from . import science_workflow as wf
    from .revision_assets import immutable
    asset=native.get('input_sha256')
    if not asset:return
    row=dict(asset=asset,method='baseline',events=events,state=native.get('state'),scores=report['metrics'],
             diagnosis=findings,decision='OBSERVED',point={},reason=report['verdict'])
    if report.get('verification'):
        row['verification']=report['verification']
    review=brief(root,doc,row)
    record=dict(history=[row],case_id=report.get('case'),state=report['verdict'],round_reviews=[review],
                independent_validation='NOT_ASSESSED',inputs=report.get('inputs'),next_actions=report.get('next'))
    encoded=wf.encode(record).encode()
    dest=Path(folder)/'baseline-review'
    dest.mkdir(exist_ok=True)
    src=dest/(hashlib.sha256(encoded).hexdigest()+'.json')
    immutable(src,encoded)
    pdf=src.with_suffix('.pdf')
    if not pdf.exists():render(src,pdf)
