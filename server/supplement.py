"""One append-only verification of Q11c 45732. Never authorize a new baseline."""
from pathlib import Path
import os,sys,time,shutil,subprocess
from contextlib import ExitStack,closing
from . import campaign as c,local_cases as lc,fluent_round as fr,windows_job as w,round_events as re
from .recovery import read,need,digest
from .case_revision import RemainingWatch
from .science_workflow import digest as fingerprint
from . import attended_revision as ar

PAIR={'result.cas.h5':'bd8f98d57a7eac74ca33691b8ca48486c92b9604f92ffc4254cec7e40c059cb0',
      'result.dat.h5':'d0e0374ecc8420470167adbcaa49d575e806b59957c2bb42649133fbe5053ec0'}

def eligible(r):
    need(r['job_root_pid']==45732 and r['solver']=='fluent' and r['saved']==PAIR
         and r['state']=='CLOSED' and r['exit_code']==r['active_at_close']==0 and r['submissions']==1
         and r['readback']['iteration_evidence']=='UNKNOWN' and r['readback']['additional_iterations'] is None
         and r['deadline_ns']==r['first_submit_ns']+14400*10**9 and r['finished_ns']<=r['deadline_ns']
         and not re.checkpoint_changed(r),'wrong original transaction')
    e=re.describe(r)
    need(e['termination']=='CONVERGED' and e['actual_iterations']==62,'no witnessed convergence')

def verify_read(r,fresh):
    need(fresh['iteration_evidence']=='MEASURED_ZERO' and fresh['additional_iterations']==0
         and fresh['iterations_before']==fresh['iterations_after']==62 and fresh['version']==r['readback']['version']
         and fresh['pid'] not in (r['ready']['pid'],r['readback']['pid']) and fresh['raw']==r['readback']['raw'],'changed reports or step')

class Evidence:
    def __init__(self,row,out,alive):
        eligible(row)
        self.row=row
        self.folder=out
        self.alive=alive
        source=out.parent/'supplement-45732'/'supplement.json'
        need(digest(source)=='ba6100701f9069cbb07bfa768238ad7386f33fc2ef08106f73a61e825ea0da6a','changed observation')
        obs=read(source)
        need(obs['original']==fingerprint(row) and obs['original_counter']=='UNKNOWN'
             and obs['original_job']==45732 and obs['observer']==36816 and obs['exit_code']==obs['active']==0
             and obs['deadline_ns']==row['deadline_ns'] and obs['pair']==PAIR,'unbound observation')
        self.fresh=obs['readback']
        verify_read(row,self.fresh)
        self.source=source
    def effective(self,row):
        self.alive()
        need(all(row.get(k)==v for k,v in self.row.items()),'original changed')
        verify_read(row,self.fresh)
        return dict(row,readback=self.fresh,original_readback=row['readback'],supplemental_evidence=str(self.source))

def run(task,p,row,alive,emit,preview):
    from . import improve_case
    def check():
        alive()
        need(time.time_ns()<row['deadline_ns'] and time.perf_counter_ns()<row['watch_end_tick'],'expired original')
    check()
    eligible(row)
    root=p.parent
    plan=read(root/read(p)['plan'])
    key=lc.identity(plan)
    orig=root/'.paper2simu-science'/fingerprint(list(key[:2]))[:24]
    prior=orig/'supplement-45732'
    out=orig/'formula-review-45732'
    from .science_review import SINGLE_30
    need(digest(p)=='403031b34e8b0bc05880fc0b7e50e9e9f8146b79c5a190a41808c4cb3ff6c7c7'
         and read(p)['metrics']==SINGLE_30 and read(orig/'submitted.json')['metrics']==SINGLE_30
         and digest(orig/'submitted.json')=='6abb1b637d37f8274e8c208412ce94ecb4b66e45b8de1c874e8eedc007b48e6f'
         and digest(prior/'improvement.json')=='ab332ccd24b77270f5623a54e2597fe1240ea6d8f3756425a619fb4e2e426d3c'
         and not read(prior/'improvement.json')['history'],'changed records')
    need(not list(prior.glob('candidate-*.json')),'prior attempt')
    need(not out.exists() and not list(orig.glob('candidate-*.json')) and c.ledger_rows(p)==[row],'prior revision or supplement')
    doc=read(p)
    need(doc['revision']['authorized'] is True and len(ar.candidates(p,doc,plan))==2 and plan['version']=='24.2','scope')
    pin=orig/'submitted.json'
    need(digest(pin)==row['science_snapshot_sha256'],'original targets changed')
    receipt=root/'stop-drill/stop.json'
    stop=read(receipt)
    need(stop['exit_code']==124 and stop['active_at_close']==0 and stop['job_root_pid']==45732
         and stop['deadline_ns']==row['deadline_ns'] and stop['input_sha256']==row['input_sha256'],'wrong stop')

    with ExitStack() as stack:
        for f in [prior/'supplement.json',prior/'improvement.json',pin,receipt,receipt.parent/stop['log'],*[Path(row['folder'])/n for n in [*PAIR,'plan.json','iteration-output.json','readback.json','saved.json']]]:
            need(f.resolve()==f,'redirected evidence')
            stack.enter_context(w.lock_input(f))
        path=c.compile_task(p,read(task))
        stack.enter_context(w.lock_input(path))
        proof=Evidence(row,out,check)
        from .science_review import checked_scores
        effective=proof.effective(row)
        scores,issues=checked_scores(doc,effective,re.describe(effective))
        need(not issues and len(scores)==4 and all(item['status'] in ('PASS','FAIL') for item in scores.values()),'unverified definitions')
        emit('DERIVATIONS_VERIFIED',scores=scores,source=str(proof.source),original='UNKNOWN',pid=proof.fresh['pid'],deadline_ns=row['deadline_ns'])
        if preview:return
        out.mkdir()
        shutil.copyfile(pin,out/'submitted.json')
        report=improve_case.run(path,True,supplement=proof)
        base,*children=c.ledger_rows(p)
        need(base==row and c.clear_to_advance(p),'base changed or unresolved')
        result=ar.audit(p,[proof.effective(base),*children],dict(state=report['state'],native='CLOSED'),history_folder=out)
        need(result and children,'revision not proven')
        fr.publish(out/'revision-audit.json',result)
        emit('REVISION_AUDIT',**result)
