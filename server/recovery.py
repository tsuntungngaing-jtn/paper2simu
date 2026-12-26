"""Only evidence. Never open a Job handle, launch a solve or change the ledger."""
from pathlib import Path
import hashlib, json, os, time, sqlite3
from contextlib import closing
PAIR=('point.cas.h5','point.dat.h5')
def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for data in iter(lambda:f.read(1048576),b''):h.update(data)
    return h.hexdigest()
def read(p):return json.loads(p.read_bytes())
def need(ok,why):
    if not ok:raise ValueError(why)
def binding(root):
    plan=read(root/'plan.json')
    release=read(root/'release.json')
    ready=read(root/'ready.json')
    need(plan['operation_id']==release['operation_id'],'release mismatch')
    return dict(run=root.name,worker=ready['pid'],version=ready['version'],paper=plan['paper'],
        case=plan['case_id'],operation=plan['operation_id'],deadline_ns=release['deadline_ns'],
        input_sha256=plan['case_sha256'],plan_sha256=digest(root/'plan.json'))
def sealed(root):
    b=binding(root)
    for d in sorted((root/'checkpoints').glob('ok-*'),reverse=True):
        try:
            if d.resolve()!=d or not d.is_dir():continue
            m=read(d/'commit.json')
            if not (m['binding']==b and m['kind']=='INTERMEDIATE' and type(m['step']) is int and
                    0<m['step']<read(root/'plan.json')['iterations'] and d.name=='ok-%010d'%m['step']
                    and 0<m['time_ns']<b['deadline_ns'] and set(m['pair'])==set(PAIR)):continue
            if all((d/n).resolve()==d/n and (d/n).is_file() and (d/n).stat().st_size>0 and
                   digest(d/n)==m['pair'][n] for n in PAIR):
                yield d,m
        except (OSError,ValueError,KeyError,TypeError):continue
def snapshot(path,job):
    path=path.resolve(strict=True)
    def stable():
        need(not any(Path(str(path)+s).exists() for s in ('-wal','-journal','-shm')),'busy or unreconciled database')
        return digest(path)
    start=stable()
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
        rows=[json.loads(x[0]) for x in db.execute('select data from cases')]
    need(start==stable(),'writer active')
    row,=[r for r in rows if r.get('job_root_pid')==job]
    return row
def hold(r,probe):
    out=dict(decision='HOLD_UNCERTAIN',allow_submit=False,allow_advance=False,write_ledger=False,
             job=r.get('job_root_pid'),state=r.get('state'),deadline_ns=r.get('deadline_ns'))
    if r.get('state') not in ('SUBMITTED','SAVING'):
        return dict(out,decision='REVIEW_NATIVE_RECEIPTS')
    if r.get('submissions')!=1 or not r.get('first_submit_ns') or r.get('deadline_ns')!=r['first_submit_ns']+14400*10**9:return out
    try:
        evidence=[]
        for k,b in [('supervisor_pid','supervisor_birth'),('job_root_pid','job_created')]:
            if not r.get(k) or not r.get(b):return out
            stamp=probe(r[k])
            evidence.append('absent' if stamp is None else ('same' if stamp==r[b] else 'reused'))
        out['identity']=evidence
        if 'same' in evidence:return dict(out,decision='OBSERVE_ORIGINAL_ONLY')
        if any(r.get(k) is not None for k in ('exit_code','finished_ns','active_at_close','stop_requested_ns','readback','saved')):return out
        return dict(out,decision='INTERRUPTED_UNCONFIRMED',descendants='UNKNOWN')
    except (KeyError,TypeError,OSError):return out
def checkpoint(session,plan,root,step):
    from .round_events import save231
    from .fluent_round import publish
    b=binding(root)
    need(b['worker']==os.getpid() and time.time_ns()<b['deadline_ns'],'wrong owner or expired')
    parent=root/'checkpoints'
    parent.mkdir(exist_ok=True)
    d=parent/('pending-%010d'%step)
    d.mkdir()
    case=d/PAIR[0]
    if plan['version'] in ('24.2','25.2'):session.settings.file.write_case_data(file_name=str(case))
    else:save231(session,case)
    hashes={}
    for name in PAIR:
        p=d/name
        need(p.resolve()==p and p.stat().st_size>0,'missing native checkpoint')
        with p.open('r+b') as f:os.fsync(f.fileno())
        hashes[name]=digest(p)
    now=time.time_ns()
    need(now<b['deadline_ns'] and b==binding(root),'expired or changed')
    publish(d/'commit.json',dict(kind='INTERMEDIATE',binding=b,step=step,pair=hashes,time_ns=now))
    d.rename(parent/('ok-%010d'%step))
def chunks(session,plan,root,stream):
    span=plan['checkpoint_interval']
    need(type(span) is int and span>=5 and not plan.get('profile'),'unsupported checkpoint plan')
    limit=plan['iterations']
    end=read(root/'release.json')['deadline_ns']
    for offset in range(0,limit,span):
        need(time.time_ns()<end,'expired')
        target=min(offset+span,limit)
        session.settings.solution.run_calculation.iterate(iter_count=target-offset)
        # The original supervisor remains armed throughout native writes.
        until=time.monotonic()+5
        while not stream.invalid and not stream.end and stream.last<target and time.monotonic()<until:time.sleep(.02)
        need(not stream.invalid and offset<stream.last<=target,'unverified segment')
        if stream.end or target==limit:return
        need(stream.last==target,'partial segment')
        checkpoint(session,plan,root,target)
