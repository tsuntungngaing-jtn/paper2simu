"""Isolated Windows Jobs only. No desktop event is synthesized as authority."""
import json
from pathlib import Path
import subprocess
import sys
import time

import pytest
from server import clinic_reconcile

SUPERVISOR="""
import sys,os,time,json
sys.path.insert(0,sys.argv[1])
from server.windows_job import OwnedJob
from server.clinic_guard import Guard
job=OwnedJob([sys._base_executable,'-I','-c','import time;time.sleep(90)'],os.getcwd(),before_create=lambda:None)
start=time.time_ns()
row=dict(folder=os.getcwd(),workflow_owner=sys.argv[2]*64,job_root_pid=job.pid,
         first_submit_ns=start,deadline_ns=start+14400*10**9,submissions=1,state='RUNNING')
guard=Guard(job,row,time.perf_counter_ns()+14400*10**9)
job.resume()
print(json.dumps(row),flush=True)
for line in sys.stdin:
    if line.strip()=='exit':
        os._exit(1)
    print(json.dumps(list(job.member_pids())),flush=True)
os._exit(1)
"""


@pytest.mark.skipif(sys.platform!="win32",reason="Windows Job")
def test_owner_loss_is_scoped(tmp_path):
    owners=[]
    rows=[]
    try:
        for name in ("a","b"):
            folder=tmp_path/name
            folder.mkdir()
            proc=subprocess.Popen([sys.executable,"-I","-B","-c",SUPERVISOR,
                                   str(Path(__file__).resolve().parents[1]),name],cwd=folder,
                                  stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
            owners.append(proc)
            rows.append(json.loads(proc.stdout.readline()))
        a,b=owners
        a.stdin.write("exit\n")
        a.stdin.flush()
        assert a.wait(timeout=10)==1
        row=rows[0]
        folder=tmp_path/"a"
        for _ in range(500):
            result=clinic_reconcile.inspect(row,folder)
            if result["classification"]=="OWNER_LOST_JOB_EMPTY":
                break
            time.sleep(.01)
        assert result["classification"]=="OWNER_LOST_JOB_EMPTY",result
        assert result["active_at_close"]==0 and not result["retry_authorized"]
        assert clinic_reconcile.inspect(row,folder)==result
        assert clinic_reconcile.inspect(dict(row,workflow_owner="b"*64),folder)["classification"]!="OWNER_LOST_JOB_EMPTY"
        for message in ("turn/completed","interrupted","idle","thread/archived"):
            # Arbitrary text is never a trusted host event.
            b.stdin.write(message+"\n")
            b.stdin.flush()
            assert rows[1]["job_root_pid"] in json.loads(b.stdout.readline())
        assert b.poll() is None
    finally:
        for proc in owners:
            if proc.poll() is None:
                proc.stdin.close()
                proc.wait(timeout=10)
        for row in rows:
            for _ in range(500):
                if clinic_reconcile.inspect(row,Path(row["folder"]))["classification"]=="OWNER_LOST_JOB_EMPTY":
                    break
                time.sleep(.01)
            else:
                pytest.fail("missing empty Job receipt")


def test_archive_callback_filters_non_events_and_repeats():
    from server.host_archive import bind_archive
    callbacks=[]
    calls=[]
    def stop(**args):
        calls.append(args)
        return dict(state="STOP_REQUESTED")
    accepted=dict(state="QUEUED_ONLY",stop_token="synthetic")
    bind_archive(callbacks.append,"a","op","key",accepted,stop)
    notify,=callbacks
    for name in ("turn/completed","turn/interrupted","thread/closed","SessionEnd","idle","EOF"):
        notify(dict(method=name,params=dict(threadId="a")))
    event=dict(method="thread/archived",params=dict(threadId="a"))
    notify(dict(event,id=7))
    notify(dict(event,params=dict(threadId="b")))
    assert not calls
    notify(event)
    notify(event)
    assert calls==[dict(operation_id="op",enrollment_sha256="key",stop_token="synthetic")]
