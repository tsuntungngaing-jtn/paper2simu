"""Admission and post-flight checks for a prepared, bounded Fluent study."""
from pathlib import Path
from . import local_cases,revision_assets,round_events
from .recovery import need,read,digest
from .science_workflow import digest as fingerprint
from .science_inputs import reconstruct

def candidates(p,doc,plan):
    cfg=doc.get('improvement',{})
    items=cfg.get('prepared',[])
    from . import adaptive_channel as ac
    dynamic=ac.enabled(doc)
    if dynamic:
        ac.contract(p.parent,doc)
    if not items:
        need(not doc.get('prepared_study'),'no prepared model')
        return {}
    from .science_review import validate_routes
    validate_routes(doc['metrics'],plan['reports'])
    req=doc.get('revision',{})
    need(req.get('authorized') is True and not req.get('input_sha256') and not doc.get('controls')
         and not doc.get('construction') and (doc.get('template_type')!='channel' or dynamic) and not cfg.get('corrections'),
         'prepared revision contract required')
    need(req.get('stop_receipt','stop-drill/stop.json')=='stop-drill/stop.json','parent stop required')
    cap=cfg.get('max_revisions','until_deadline')
    need(cap=='until_deadline' or type(cap) is int and cap>0,'invalid revision budget')
    root=p.parent
    need((root/doc['paper_file']).is_file(),'article unavailable')
    chosen,_,_=reconstruct(root,doc)
    variables={k:i['variable'] for k,i in chosen.items() if i.get('variable')}
    need(variables and all(i['selected'] for i in chosen.values()),'unresolved or fixed inputs')
    start={k:v['value'] for k,v in variables.items()}
    for item in items:
        if dynamic:
            ac.check_point(doc,start,item['point'])
            ac.builder.candidate(root,doc,dict(inputs=chosen,binding=dict(asset_sha256=plan["case_sha256"])),plan,item["point"])
        path=root/item['case']
        need(path.resolve(strict=True)==path and path.is_relative_to(root) and item['point']!=start,'external or unchanged case')
    axis=cfg.get('resolution_axis')
    if axis is not None:
        need(axis=='mesh_cells' and set(start)=={axis} and doc.get('prepared_study') is True,'only mesh resolution')
        counts=[start[axis]]+[a['point'][axis] for a in items]
        need(all(type(v) is int and v>0 for v in counts) and counts==sorted(set(counts)),'expected strictly increasing cell counts')
    return revision_assets.cases(root,cfg,{k:v['bounds'] for k,v in variables.items()},plan['case_sha256'])

def audit(p,rows,result,*,history_folder=None):
    doc=read(p)
    plan=read(p.parent/doc['plan'])
    pool=candidates(p,doc,plan)
    base,*children=rows
    state=result.get('state')
    need(state not in (None,'BLOCKED') and result.get('native')=='CLOSED','blocked campaign')
    from . import adaptive_channel as ac
    if ac.enabled(doc):
        report,token=ac.recover(p,doc,plan,pool,rows,p.parent/'.paper2simu-science'/fingerprint(list(local_cases.identity(plan)[:2]))[:24])
    if not children and not pool:
        return
    need(pool,'unmapped revision family')
    need(base['input_sha256']==plan['case_sha256'] and base['deadline_ns']-base['first_submit_ns']==14400*10**9,'base mismatch')
    used=set()
    end=base['deadline_ns']
    prev=base['first_submit_ns']
    for i,row in enumerate(rows):
        h=row['input_sha256']
        need(h not in used and local_cases.identity(row)==local_cases.identity(plan) and
             row['state']=='CLOSED' and row['submissions']==1 and row['exit_code']==row['active_at_close']==0
             and row['first_submit_ns']==base['first_submit_ns'] and row['deadline_ns']==end
             and row['readback']['additional_iterations']==0 and not round_events.checkpoint_changed(row),'unverified native revision')
        used.add(h)
        if i:
            need(row['revision_of']==base['input_sha256'] and h in pool and row['metrics']==doc['metrics']
                 and prev<=row['revision_submit_ns']<=row['finished_ns'],'wrong revision parent, targets or time')
        need(prev<=row['finished_ns']<=end,'late result')
        prev=row['finished_ns']
    if not children and state in ('PASS','CONDITIONAL_PASS'):
        return
    folder=p.parent/'.paper2simu-science'/fingerprint(list(local_cases.identity(plan)[:2]))[:24]
    if history_folder is not None:folder=history_folder
    imp=read(folder/'improvement.json')
    need(imp['state']==state and len(imp['history'])==len(rows),'unbound improvement history')
    need(state in ('CONDITIONAL_PASS','BUDGET_EXHAUSTED','EXHAUSTED','INSUFFICIENT_TIME','PREPARED_EXHAUSTED'),'revision needs review')
    from .improve_case import assess
    from .assumption_search import retain
    best=None
    summary=[]
    axis=doc.get('improvement',{}).get('resolution_axis')
    for n,(row,item) in enumerate(zip(rows,imp['history'])):
        h=row['input_sha256']
        if n:
            if axis:
                need(h==list(pool)[n-1] and item['method']=='ORDERED_RESOLUTION','wrong mesh order')
            link=read(folder/('candidate-'+h+'.json'))
            need(link['asset']==h and link['plan_sha256']==row['plan_sha256'] and
                 item['point']==pool[h]['point']==link['point'],'wrong candidate')
        trial,err=assess(doc,row,item['point'])
        need(not err and item.get("residuals")==trial.get("residuals") and item['asset']==h and item['scores']==trial['scores'],'score mismatch')
        if not n and ac.enabled(doc):
            need(item["point"]=={k:v["value"] for k,v in imp["variables"].items()},"wrong starting point")
        if n and ac.enabled(doc):
            past=imp["history"][:n]
            expected=ac.explain(doc,past,best,item["point"],item["method"])
            if link.get("generated_channel"):
                raw,why=ac.propose(doc,{k:v["bounds"] for k,v in imp["variables"].items()},past,best)
                pt,how,source=ac.review(p.parent,doc,report,folder,past,best,raw,why,token,end,True)
                need((pt,how)==(item["point"],item["method"]),"wrong generated proposal")
                expected["source_review"]=source
            need(link["analysis"]==item["analysis"]==expected and item["observed"]==ac.compare(trial,expected),
                 "analysis mismatch")
        keep=retain(best,trial)
        need(item['decision']==('KEEP' if keep else 'REVERT'),'wrong selection')
        if keep:best=trial
        need(item['selected_after']==best['asset'],'missing rollback')
        source=(item.get("analysis") or {}).get("source_review") or {}
        summary.append(dict(asset=h,method=item.get("method","baseline"),actual_iterations=trial.get("events",{}).get("actual_iterations"),
                   proposal_role="agent" if source.get("applied") else ("prepared" if n and not link.get("generated_channel") else "algorithm" if n else "baseline"),
                   source_review=source,prediction=item.get("analysis"),observed=item.get("observed"),
                   next_point=imp["history"][n+1]["point"] if n+1<len(rows) else None,
                   point=item['point'],scores=item['scores'],decision=item['decision'],
                   failed=[k for k,v in item['scores'].items() if v['status']=='FAIL'],selected=best['asset']))
    need(imp['best']['asset']==best['asset'] and (state=='CONDITIONAL_PASS')==all(v['status']=='PASS' for v in best['scores'].values()),'verdict mismatch')
    return dict(state=state,kind='ORDERED_RESOLUTION' if axis else 'CONDITIONAL_EXPLORATION',
                last_verified_asset=rows[-1]['input_sha256'],rounds=summary,deadline_ns=end,scientific_pass=state=='CONDITIONAL_PASS',independent_validation='NOT_RUN')
