"""Independent wall/monotonic guard, bound to one kernel Job, never a PID lookup."""
import json,os,sys,time
from pathlib import Path

def child(args):
    import ctypes as c
    from ctypes.wintypes import HANDLE
    job,owner,stop,ready,deadline,end=map(int,args[:6])
    token=args[6]
    margin=int(args[7])
    k=c.WinDLL("kernel32",use_last_error=True)
    handles=(HANDLE*2)(owner,stop)
    if not k.SetEvent(HANDLE(ready)):raise c.WinError(c.get_last_error())
    reason="GUARD_ERROR"
    try:
        while True:
            left=min(deadline-time.time_ns(),end-time.perf_counter_ns())
            left-=margin
            if left<=0:
                reason="DEADLINE"
                break
            rc=k.WaitForMultipleObjects(2,handles,False,min(50,max(1,left//1000000)))
            if rc==0:
                reason="OWNER_LOST"
                break
            if rc==1:
                if min(deadline-time.time_ns(),end-time.perf_counter_ns())<=margin:
                    reason="DEADLINE"
                    break
                reason="DISARMED"
                return
            if rc!=258:raise c.WinError(c.get_last_error())
    finally:
        start=time.time_ns()
        ok=None if reason=="DISARMED" else bool(k.TerminateJobObject(HANDLE(job),124))
        err=c.get_last_error() if ok is False else None
        with open("guard-"+token+".json","x",encoding="utf8") as f:
            json.dump(dict(reason=reason,token=token,deadline_ns=deadline,end_tick=end,
                margin_ns=margin,request_ns=start,returned_ns=time.time_ns(),terminated=ok,winerror=err,pid=os.getpid()),f)
            f.flush()
            os.fsync(f.fileno())
        if ok is False:raise c.WinError(err)
        if reason in ("OWNER_LOST","DEADLINE") and len(args)==10:
            # Query the inherited Job itself. Preserve the request receipt even
            # if the host kills this guard before emptiness can be witnessed.
            class Accounting(c.Structure):
                _fields_=[("times",c.c_longlong*4),("faults",c.c_uint32),
                          ("total",c.c_uint32),("active",c.c_uint32),("terminated",c.c_uint32)]
            info=Accounting()
            while True:
                if not k.QueryInformationJobObject(HANDLE(job),1,c.byref(info),c.sizeof(info),None):
                    raise c.WinError(c.get_last_error())
                if not info.active:
                    break
                time.sleep(.01)
            with open("guard-"+token+"-empty.json","x",encoding="utf8") as f:
                json.dump(dict(reason=reason,token=token,pid=os.getpid(),deadline_ns=deadline,
                               end_tick=end,workflow_owner=args[8],job_root_pid=int(args[9]),
                               active_at_close=0,empty_observed_ns=time.time_ns()),f)
                f.flush()
                os.fsync(f.fileno())

if __name__=="__main__":
    child(sys.argv[1:])
    sys.exit(0)

class Guard:
    def __init__(self,job,row,end):
        import subprocess,uuid,win32api,win32event,win32con
        self.row=row
        self.margin=min(2_000_000_000,max(0,min(end-time.perf_counter_ns(),
                        row["deadline_ns"]-time.time_ns())-1_000_000_000)//10)
        self.stop=win32event.CreateEvent(None,True,False,None)
        ready=win32event.CreateEvent(None,True,False,None)
        self.token=uuid.uuid4().hex
        self.path=Path(row["folder"])/("guard-"+self.token+".json")
        me=win32api.GetCurrentProcess()
        copies=[]
        scope=[row["workflow_owner"],str(job.pid)] if row.get("workflow_owner") else []
        try:
            for h,rights in [(job.job,12 if scope else 8),(me,win32con.SYNCHRONIZE),(self.stop,win32con.SYNCHRONIZE),(ready,2)]:
                copies.append(win32api.DuplicateHandle(me,h,me,rights,True,0))
            ids=list(map(int,copies))
            si=subprocess.STARTUPINFO()
            si.lpAttributeList={"handle_list":ids}
            self.p=subprocess.Popen([sys._base_executable,"-I","-S","-B",str(Path(__file__).resolve()),
                *map(str,ids),str(row["deadline_ns"]),str(end),self.token,str(self.margin),*scope],
                cwd=row["folder"],startupinfo=si,close_fds=True,creationflags=subprocess.CREATE_NO_WINDOW)
        finally:
            for h in copies:h.Close()
        if win32event.WaitForSingleObject(ready,5000)!=0 or self.p.poll() is not None:
            job.terminate()
            win32event.SetEvent(self.stop)
            raise RuntimeError("HOLD_GUARD_START")
        row["guard"]=dict(token=self.token,pid=self.p.pid,job_root_pid=job.pid,end_tick=end,
                          deadline_ns=row["deadline_ns"],margin_ns=self.margin,state="ARMED")

    def verify(self):
        if self.p.poll() is not None:raise RuntimeError("HOLD_GUARD_EXIT")
        m=self.row["guard"]
        if min(m["end_tick"]-time.perf_counter_ns(),m["deadline_ns"]-time.time_ns())<=self.margin:
            raise TimeoutError("guard cutoff reached")

    def close(self):
        import win32event
        win32event.SetEvent(self.stop)
        rc=self.p.wait(timeout=5)
        result=json.loads(self.path.read_bytes())
        if rc or result["token"]!=self.token or result["pid"]!=self.p.pid:
            raise RuntimeError("HOLD_GUARD_RECEIPT")
        self.row["guard"].update(state=result["reason"],receipt=result)
        if result["reason"]!="DISARMED":
            self.row["stop_requested_ns"]=result["request_ns"]
            raise TimeoutError("independent guard "+result["reason"])
