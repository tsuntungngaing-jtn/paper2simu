"""Portable read-only round reconciliation. No solver imports."""
import json,hashlib,sys,textwrap,math
from pathlib import Path
from collections import Counter
def read(f):
    return json.loads(f.read_text(encoding='utf-8-sig'))
def digest(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()
def reconcile(source,fields=None):
    source=Path(source)
    data=read(source)
    rows=data['history']
    if not isinstance(rows,list):raise ValueError('history')
    ids=[x.get('asset') for x in rows]
    if any(not isinstance(x,str) or not x for x in ids) or len(ids)!=len(set(ids)):
        raise ValueError('missing or ambiguous asset identity')
    base=source.parent.resolve()
    notes={}
    gaps=[]
    for pointer in data.get('decisions',[]):
        name=str(pointer).replace(chr(92),'/').split('/')[-1]
        f=(base/name).resolve()
        if f.parent!=base or f.suffix!='.json' or not f.is_file():
            gaps.append('missing decision '+name)
            continue
        n=read(f)
        key=n.get('asset')
        if key not in ids or key in notes:raise ValueError('unmatched or duplicate decision')
        notes[key]=(n,digest(f))
    side=base/'round-evidence.json'
    m=read(side) if side.exists() else {}
    native=read(Path(fields)) if fields else {}
    if set(native)-set(ids):raise ValueError('unrelated field data')
    reviews={item['asset']:item for item in data.get('round_reviews',[])}
    if len(reviews)!=len(data.get('round_reviews',[])) or set(reviews)-set(ids):
        raise ValueError('invalid round review identity')
    details=[]
    retained=None
    for i,row in enumerate(rows):
        key=ids[i]
        e=m.get('rounds',{}).get(str(i+1),{})
        if e and e.get('asset')!=key:raise ValueError('sidecar asset mismatch')
        nr=notes.get(key)
        n,sha=nr if nr else ({},None)
        agent=n.get('agent') or {}
        follow=agent.get('followup') or {}
        design=n.get('design') or {}
        x=native.get(key,{})
        if 'index' in x and x['index']!=i:raise ValueError('field index mismatch')
        if row.get('decision')=='KEEP':retained=key
        if row.get('selected_after') and retained!=row['selected_after']:gaps.append('retention mismatch '+str(i))
        status='END'
        if i+1<len(rows):
            status='MATCH' if n.get('point') is not None and n['point']==rows[i+1].get('point') else 'MISSING' if not n else 'MISMATCH'
            if status!='MATCH':gaps.append('transition '+str(i)+' '+status)
        elif n:status='PROPOSED_ONLY'
        prior=rows[i-1].get('point') or {} if i else {}
        point=row.get('point') or {}
        changes={k:[prior.get(k),point.get(k)] for k in sorted(set(prior)|set(point)) if prior.get(k)!=point.get(k)}
        details.append(dict(review=reviews.get(key),index=i,asset=key,changes=changes,record=row,field=x,sidecar=e,
          next_proposal=dict(effective=agent.get('effective'),excluded=agent.get('excluded'),block=agent.get('review_block'),linked=agent.get('linked_evidence'),sha256=sha,status=status,point=n.get('point'),method=n.get('method'),stage=design.get('stage'),plateau=design.get('plateau'),agent_mode=agent.get('mode'),answer=agent.get('answer'),applied=agent.get('applied'),hits=[{k:t.get(k) for k in ('id','book','locator')} for t in follow.get('hits',[])])))
    best=(data.get('best') or {}).get('asset')
    if best and best!=retained:gaps.append('best mismatch')
    return dict(review_error=data.get('review_error'),original_hash=data.get("original_hash"),source=digest(source),fields=digest(Path(fields)) if fields else None,sidecar=digest(side) if side.exists() else None,
        case=m.get('case') or data.get('case_id') or (rows[0].get('events',{}).get('job_key') or [])[1:3] if rows else m.get('case'),meta=m,state=data.get('state'),validation=data.get('independent_validation'),
        inputs=data.get('inputs'),next_actions=data.get('next_actions'),baseline=data.get('baseline_report'),first=data.get('first_submit_ns'),deadline=data.get('deadline_ns'),
        retained=ids.index(best) if best in ids else None,counts=dict(Counter(x.get('decision','UNKNOWN') for x in rows)),gaps=gaps,details=details)
def render(source,target,fields=None):
    import fitz
    target=Path(target)
    a=reconcile(source,fields)
    rows=a['details']
    doc=fitz.open()
    page=None
    y=0
    def val(x):
        if x is None:return '未记录'
        if isinstance(x,float):return format(x,'.7g')
        return x if isinstance(x,str) else json.dumps(x,ensure_ascii=False,default=str)
    def put(x,y,t,size=10,color=(.05,.19,.27)):
        page.insert_text((x,y),t,fontsize=size,fontname='china-s' if not t.isascii() else 'helv',color=color)
    def start(title):
        nonlocal page,y
        page=doc.new_page(width=595,height=842)
        page.draw_rect((0,0,595,78),color=None,fill=(.035,.14,.21))
        put(36,28,'PAPER2SIMU    /    RESEARCH REVIEW                                      %03d'%len(doc),10,(.39,.87,.79))
        put(36,59,title,17,(1,1,1))
        put(36,818,'Source SHA256    '+a['source'],8)
        y=107
    def line(label,x):
        nonlocal y
        text=val(x)
        for i,t in enumerate(textwrap.wrap(text,82 if text.isascii() else 45) or ['-']):
            if y>788:start('记录续页')
            if i==0:put(36,y,label,9,(.01,.42,.39))
            put(132,y,t,9)
            y+=14
        y+=5
    start('研究范围与结论')
    for k,label in [('case','任务'),('state','结束状态'),('counts','程序取舍'),('retained','程序选中序号'),('validation','独立验证'),('first','首次提交 ns'),('deadline','原截止 ns'),('gaps','记录关联异常')]:line(label,a[k])
    if a.get('original_hash'):line('原始账本',a['original_hash'])
    if a.get('review_error'):line('诊断未完成',a['review_error'])
    line('范围','R0 为首条，后续按原序编号。提议、实际输入、优化器保留与物理有效性分别记录。关联一致仅表示记录相符。')
    if not rows:line('证据不足','无逐轮记录')
    for k in ['objective','baseline','scope','resources']:line(k,a['meta'].get(k))
    line('建议采纳记录',dict(Counter(str(x['next_proposal']['applied']) for x in rows if x['next_proposal']['sha256'])))
    line('决策衔接',dict(Counter(x['next_proposal']['status'] for x in rows)))
    line('附表','配套 audit.json 留存逐轮原始值、极值位置、证据定位与完整决策信息。仅供任务内复核。')
    if a.get('inputs'):
        start('论文输入与来源')
        for key,v in a['inputs'].items():
            line('输入项',key);line('取值与依据',v)
    if a.get('next_actions'):line('下一步',a['next_actions'])
    start('指标定义与来源')
    seen=set()
    for item in rows:
        for k,v in (item['record'].get('scores') or {}).items():
            if not isinstance(v,dict):continue
            obj={n:v.get(n) for n in ['definition','source','reference','unit','mode','formula']}
            sig=(k,val(obj))
            if sig not in seen:
                seen.add(sig);line('R%d'%item['index'],k);line('口径',obj)
    start('逐次选参与取舍')
    for item in rows:
        r=item['record']
        if y>715:start('逐次选参与取舍')
        line('R%d'%item['index'],[r.get('method'),r.get('point'),r.get('decision'),r.get('reason')])
        for k,v in (r.get('scores') or {}).items():
            if isinstance(v,dict):line('实测 / 误差',k+'   '+val(v.get('actual'))+' '+str(v.get('unit',''))+'  /  '+val(v.get('error'))[:14]+' '+str(v.get('mode','')))
    for item in rows:
        i=item['index'];r=item['record'];e=item['sidecar'];n=item['next_proposal']
        start('R%d    /    实测与下一步依据'%i)
        line('资产',item['asset']);line('输入',r.get('point'));line('相邻变化',item['changes'])
        for k in ['method','state','events','decision','reason','selected_after','analysis','observed','diagnosis']:
            if k=='events':
                line('原生记录',{name:r.get('events',{}).get(name) for name in ['actual_iterations','termination','save','reopen','reopen_iterations']})
            elif k in r:line(k,r[k])
        if item['field']:
            line('原生量',{k:val(v) for k,v in item['field'].get('raw',{}).items()})
            line('极值区域',list(item['field'].get('extrema',{})))
        for k in ['round','agents','hypothesis','knowledge','physics','evidence','next']:
            if k in e:line(k,e[k])
        review=item.get('review')
        if review:
            if review.get('origin')=='RETROSPECTIVE':line('来源','事后重建，不是当轮 Agent 调用凭证')
            line('本轮状态',review['mode'])
            line('重点与检索',[review['focus'],review['query']])
            for c in review['checks']:
                line('实测减参考', [c['metric'],c['signed'],c['unit'],'绝对偏差变化',c['change_in_abs_gap']])
            for ref in review['references']:
                line('候选证据',[ref['id'],ref['book'],ref['locator']])
            for k,label in [('prior_test','上轮验证建议'),('attribution','归因限制'),('hypothesis','待证假设'),('test','验证动作'),('alternative','反证分支')]:
                if k in review:line(label,review[k])
        line('下一轮对应',n['status'])
        if n['sha256']:
            for k,v in n.items():
                if k=='hits':line('检索证据编号',[x.get('id') for x in v])
                elif k!='status':line(k,v)
        if not e:line('补充回执','未提供独立角色与物理审查补充记录')
    start('策略切换与可信范围')
    prev=None
    for item in rows:
        method=item['record'].get('method')
        if method!=prev:line('R%d'%item['index'],[prev,method,item['record'].get('reason')])
        prev=method
    for k in ['process','physics','accuracy','limitations']:line(k,a['meta'].get(k))
    line('说明','未记录的复核不作通过推断。未采用的建议不作为执行依据。原生场统计不自动证明能量闭合。')
    if target.exists() or target.with_suffix('.audit.json').exists():raise FileExistsError(target)
    with target.with_suffix('.audit.json').open('x',encoding='utf8') as out:json.dump(a,out,ensure_ascii=False,indent=2)
    doc.save(str(target),deflate=True);doc.close()
    return a
if __name__=='__main__':
    result=render(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3] if len(sys.argv)>3 else None)
    print(len(result['details']),result['counts'],result['gaps'])
