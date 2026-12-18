"""Run from an independent local terminal. No retries, Job handles or ledger writes."""
from pathlib import Path
import sys, json, subprocess, os, time, argparse, hashlib

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("mode",choices=("workflow","compare"))
    ap.add_argument("task",type=Path)
    ap.add_argument("--execute",action="store_true")
    ap.add_argument("--require-independent",action="store_true",
                    help="refuse launch inside any outer Windows Job")
    args=ap.parse_args()
    task=args.task.resolve(strict=True)
    root=Path(__file__).resolve().parent
    scripts=root/"scripts"
    command=[sys.executable,"-I","-B","-X","utf8"]
    if args.mode=="compare":
        command += [str(scripts/"case_flow.py"),"compare",str(task)]
    else:
        command += [str(scripts/"project_cli.py"),"workflow",str(task)]
        if args.execute:
            command.append("--built")
    if args.execute:
        command.append("--execute")
    out=task.parent/("witness-"+str(time.time_ns()))
    out.mkdir()
    def emit(**fields):
        record=dict(time_ns=time.time_ns(),**fields)
        with (out/"events.jsonl").open("a",encoding="utf8") as f:
            print(json.dumps(record),file=f,flush=True)
            os.fsync(f.fileno())
    import win32api,win32job
    outer=bool(win32job.IsProcessInJob(win32api.GetCurrentProcess(),None))
    emit(event="REQUEST",command=command,witness=os.getpid(),outer_job=outer,
         task_sha256=hashlib.sha256(task.read_bytes()).hexdigest(),
         manifest_sha256=hashlib.sha256((root/"RELEASE_MANIFEST.json").read_bytes()).hexdigest())
    print(out,flush=True)
    if outer and args.require_independent:
        emit(event="REFUSED_OUTER_JOB")
        return 2
    with (out/"stdout.log").open("xb") as stdout,(out/"stderr.log").open("xb") as stderr:
        child=subprocess.Popen(command,stdin=subprocess.DEVNULL,stdout=stdout,stderr=stderr,close_fds=True)
        try:
            emit(event="CLI_STARTED",launcher_pid=child.pid)
        finally:
            code=child.wait()
        emit(event="CLI_EXIT",launcher_pid=child.pid,code=code)
    if args.mode=="workflow" and args.execute:
        with (out/"archive.log").open("xb") as log:
            result=subprocess.run(command[:-2]+["--archive",str(out/"archive")],
                                  stdout=log,stderr=subprocess.STDOUT)
        emit(event="ARCHIVE_EXIT",code=result.returncode,export_only=True)
        if result.returncode and not code:
            return 2
    return code

if __name__=="__main__":
    sys.exit(main())
