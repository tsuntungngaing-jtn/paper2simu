"""One continuation under the surviving outer Job. No release, initialization or ledger write."""
from pathlib import Path
import os,sys,time,json,traceback
from contextlib import ExitStack
from . import recovery as rec,fluent_round as fr,windows_job as w
need,read=rec.need,rec.read

def resume(job,paths,seen,alive,emit,*,original_owner_birth=None):
    from .campaign import ledger_rows
    from .local_cases import Watch
    import win32api,win32process
    alive()
    need(job.active()==0,"old members remain")
    active=[(p,r) for p in paths for r in ledger_rows(p) if r.get("state") in ("SUBMITTED","SAVING")]
    need(len(active)==1,"ambiguous transaction")
    p,r=active[0]
    folder=Path(r['folder'])
    need(folder.resolve()==folder and folder.parent==p.parent/'.paper2simu-local' and folder.name.startswith('run-'),'folder mismatch')
    plan=read(folder/'plan.json')
    original=read(p.parent/read(p)['plan'])
    need(original.get('allow_checkpoint_continue') is True and all(original.get(k)==plan.get(k) for k in
         ('paper','case_id','operation_id','iterations','version','reports','checkpoint_interval','case_sha256','allow_checkpoint_continue')),'different plan')
    need(r['state']=='SUBMITTED' and r['solver']=='fluent' and r['submissions']==1 and
         r['deadline_ns']==r['first_submit_ns']+14400*10**9 and time.time_ns()<r['deadline_ns']
         and r['supervisor_birth']>=(job.created_at if original_owner_birth is None else original_owner_birth) and (r['supervisor_pid'],r['supervisor_birth'],r['job_root_pid'],r['job_created']) in seen,'identity or deadline')
    need(rec.hold(r,w.process_identity)['decision']=='INTERRUPTED_UNCONFIRMED','not orphaned')
    need(not any((folder/n).exists() for n in ('returned.json','saved.json','result.cas.h5','result.dat.h5','readback.json','solve-error.log','iteration-output.json','settled.json')),'terminal evidence')
    pair,m=next(rec.sealed(folder))
    b=m['binding']
    need(b['worker']==r['ready']['pid'] and b['version']==r['ready']['version'] and b['deadline_ns']==r['deadline_ns']
         and b['input_sha256']==r['input_sha256']==original['case_sha256'] and m['time_ns']>=r['first_submit_ns']
         and (b['paper'],b['case'],b['operation'])==(r['paper'],r['case_id'],r['operation_id']),'checkpoint mismatch')
    target=folder/'continuation'
    target.mkdir()
    end=r['deadline_ns']
    watch=Watch(job,dict(deadline_ns=end))
    watch.end=r['watch_end_tick']
    def check():
        alive()
        need(watch.stopped is None and watch.remaining()>0,'original deadline expired')
    check()
    watch.thread.start()
    try:
        with ExitStack() as stack:
            for file in [folder/'plan.json',folder/'release.json',folder/'ready.json',pair/'commit.json',*(pair/n for n in rec.PAIR)]:
                stack.enter_context(w.lock_input(file))
            need((pair,m)==next(rec.sealed(folder)),'changed')
            fr.publish(target/'intent.json',dict(point=pair.name,step=m['step'],pair=m['pair'],deadline_ns=end,original_job=r['job_root_pid'],supervisor=r['supervisor_pid'],owner=os.getpid()))
            for phase in ('advance','verify'):
                check()
                cmd=[sys.executable,'-I','-B','-c','import sys;sys.path.insert(0,sys.argv[1]);from server.checkpoint_continue import worker;worker(sys.argv[2])',str(Path(__file__).resolve().parents[1]),phase]
                proc,thread,pid,_=w.create_in_job(cmd,str(target),job.job)
                try:
                    check()
                    need(pid in job.member_pids(),'uncontained')
                    emit('CONTINUATION',phase=phase,pid=pid,step=m['step'],deadline_ns=end)
                    need(win32process.ResumeThread(thread)==1,'resume')
                    exited_at=None
                    while job.active():
                        check()
                        if win32process.GetExitCodeProcess(proc)==0:
                            if exited_at is None:exited_at=time.monotonic()
                            if time.monotonic()-exited_at>=60:
                                # Only this phase was admitted after the outer Job was observed empty.
                                check()
                                result=read(target/('progress.json' if phase=='advance' else 'verified.json'))
                                saved=read(target/'progress.json')
                                need(saved['after']>m['step'] and saved['pair']=={n:rec.digest(target/n) for n in ('result.cas.h5','result.dat.h5')},'unsafe cleanup')
                                need(w.process_identity(result['pid']) is None,'worker still live')
                                from .standalone import wait_empty
                                emit('RESIDUAL_CLEANUP_NOT_NORMAL_EXIT',phase=phase,members=list(job.member_pids()))
                                job.terminate()
                                wait_empty(job)
                                break
                        time.sleep(.1)
                    check()
                    need(win32process.GetExitCodeProcess(proc)==0,'continuation worker failed')
                finally:
                    win32api.CloseHandle(thread)
                    win32api.CloseHandle(proc)
            saved=read(target/'progress.json')
            rb=read(target/'verified.json')
            need(saved['pid']!=rb['pid'] and rb['before']==rb['after']==saved['after']>m['step']
                 and saved['pair']=={n:rec.digest(target/n) for n in ('result.cas.h5','result.dat.h5')},'unverified')
            check()
            emit('CONTINUED_REVIEW_REQUIRED',start=m['step'],finish=rb['after'],active=job.active(),deadline_ns=end)
    finally:
        watch.close()

def worker(phase):
    try:
        import ansys.fluent.core as pf
        from .round_events import save231
        d=Path.cwd()
        plan=read(d.parent/'plan.json')
        intent=read(d/'intent.json')
        need(d.name=='continuation' and phase in ('advance','verify') and os.getppid()>0,'wrong stage')
        version=plan['version']
        from .clinic_urf import PROFILES
        need(version in PROFILES,"unknown checkpoint route")
        if version=="25.2":
            need(pf.__version__==PROFILES[version][1],"changed PyFluent version")
        s=fr.launch(False) if version in ('23.1','23.1.0') else pf.launch_fluent(product_version=version,mode='solver',dimension=3,precision='double',processor_count=1,ui_mode='no_gui',start_watchdog=False,cwd=str(d))
        try:
            need(str(s.get_fluent_version())==read(d.parent/'ready.json')['version'],'solver changed')
            first=phase=='advance'
            src=d.parent/'checkpoints'/intent['point'] if first else d
            prev=intent if first else read(d/'progress.json')
            names=rec.PAIR if first else ('result.cas.h5','result.dat.h5')
            with ExitStack() as stack:
                for n in names:stack.enter_context(w.lock_input(src/n))
                need(prev['pair']=={n:rec.digest(src/n) for n in names},'changed files')
                s.settings.file.read_case_data(file_name=str(src/names[0]))
            def measure(label):
                if first:return fr.iteration_count(s,checkpoint_read=True)
                import re
                point=s.scheme_eval.string_eval("(rpgetvar 'autosave/solution-points)")
                points=list(map(int,re.findall(r"\((\d+)\s+\(unsteady\?",point)))
                end=time.monotonic()+8
                while True:
                    steps,curves=s.monitors.get_monitor_set_data("residual")
                    last=int(steps[-1]) if len(steps) else None
                    valid=(last and points==[intent['step'],last] and last>points[0]
                           and {"continuity","energy"}<=set(curves)
                           and list(steps)==list(range(1,last+1)))
                    if valid or time.monotonic()>=end:break
                    time.sleep(.2)
                fr.publish(d/(label+'.json'),dict(points=points,count=len(steps),last=last,valid=bool(valid)))
                need(valid,'solution points or residual history mismatch')
                return last
            before=measure('before')
            need(before==(intent['step'] if first else prev['after']) and time.time_ns()<intent['deadline_ns'],'unexpected step')
            if first:
                left=plan['iterations']-before
                need(left>0,'nothing remaining')
                from .fluent_trace import Stream,_STEP
                stream=Stream(plan['iterations'])
                stream.last=before
                def feed(text,*args,**kwargs):
                    for line in str(text).splitlines():
                        match=_STEP.fullmatch(line)
                        if match and int(match[1])==before and not stream.lines and int(match[3])==left:continue
                        stream.feed(line)
                token=s.transcript.register_callback(feed)
                s.settings.solution.run_calculation.iterate(iter_count=left)
                until=time.monotonic()+5
                while not stream.invalid and not stream.end and stream.last<plan['iterations'] and time.monotonic()<until:time.sleep(.05)
                s.transcript.unregister_callback(token)
                need(not stream.invalid and (stream.end or stream.last==plan['iterations']),'ambiguous stream')
                fr.publish(d/'residuals.json',dict(start=before,lines=stream.lines))
                if version in ('23.1','23.1.0'):save231(s,d/'result.cas.h5')
                else:s.settings.file.write_case_data(file_name=str(d/'result.cas.h5'))
                after=stream.last
                need(type(after)==int and before<after<=plan['iterations'],'no progress')
                fr.publish(d/'progress.json',dict(pid=os.getpid(),before=before,after=after,pair={n:rec.digest(d/n) for n in ('result.cas.h5','result.dat.h5')}))
            else:
                raw=s.settings.solution.report_definitions.compute(report_defs=plan['reports'])
                after=measure('after')
                need(raw and after==before,'readback drift')
                fr.publish(d/'verified.json',dict(pid=os.getpid(),before=before,after=after,raw=raw,opened_pair=prev['pair']))
        finally:s.exit()
    except BaseException:
        Path(phase+'-error.txt').write_text(traceback.format_exc())
        raise


def confirm_early(d,row,a,b,limit):
    # Called only inside original reconciliation after both supervised processes exit.
    from .fluent_trace import Stream
    intent=read(d/'intent.json')
    first,last=a['before'],a['after']
    need(all(type(i) is int for i in [limit,first,last,b['before'],b['after'],intent['step']])
         and 0<first<last<limit and b['before']==b['after']==last,'invalid early extent')
    need(intent['original_job']==row['job_root_pid'] and intent['supervisor']==row['supervisor_pid']
         and intent['deadline_ns']==row['deadline_ns'] and intent['step']==first,'unbound continuation')
    need(b['opened_pair']==a['pair'] and a['pid']!=b['pid'],'wrong reader')
    for name in ('before','after'):
        r=read(d/(name+'.json'))
        need(r['valid'] is True and r['count']==r['last']==last and r['points']==[first,last],'history drift')
    raw=read(d/'residuals.json')
    need(raw['start']==first and isinstance(raw['lines'],list),'wrong origin')
    stream=Stream(limit)
    stream.last=first
    for i,line in enumerate(raw['lines']):
        prev=stream.last
        need(type(line)==str and len(line.splitlines())==1,'invalid line')
        stream.feed(line)
        need(not stream.invalid and len(stream.lines)==i+1 and
             stream.last==prev+(0 if stream.end else 1),'missing or invalid residual')
    need(stream.last==last and stream.end,'no native convergence')
