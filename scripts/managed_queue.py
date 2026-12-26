"""Drive the original enrolled MCP services in frozen order on the approved host."""
import argparse
import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

if __name__ == "__main__":
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from server import fyp_managed as queue, science_workflow as wf
from server.fyp_legacy import direct, require, sha


def selection(profiles):
    """Host supplies the existing registrations, never a path from a paper or a tool."""
    entries = {}
    file = pin = None
    for profile, digest in profiles:
        profile = direct(Path(profile).absolute())
        require(sha(profile)==digest, "changed host registration")
        cfg = wf.read(profile)
        root = Path(cfg["root"])
        register = direct(queue.register(root))
        require(cfg["fyp_sha256"]==sha(register) and file in (None,register)
                and root.name not in entries, "mixed or duplicate enrollment")
        file, pin = register, cfg["fyp_sha256"]
        entries[root.name] = (profile, digest, cfg["operation_id"])
    frozen = wf.read(file)
    cases = frozen["cases"]
    require(entries.keys()==cases.keys() and all(entries[k][2]==v["operation_id"]
            for k,v in cases.items()), "supply exactly the frozen case registrations")
    return file, pin, cases, entries


def head(file,pin,cases,entries,archived=None):
    require(sha(file)==pin, "changed queue")
    ledger = file.parent/".fyp.sqlite3"
    done = {}
    if ledger.exists():
        with closing(sqlite3.connect(direct(ledger).as_uri()+"?mode=ro",uri=True)) as db:
            for stamp,name,raw in db.execute("SELECT pin,name,event FROM journal ORDER BY rowid"):
                event = wf.decode(raw)
                require(stamp==pin and event["owner"]==entries[name][1], "foreign queue receipt")
                done[name] = event
    from server.fyp_incident import apply as apply_incidents
    apply_incidents(file.parent,wf.read(file),pin,done)
    if archived is not None:
        archived.update(k for k,v in done.items() if "incident" in v)
    current = next((k for k in cases if not done.get(k,{}).get("complete")),None)
    if current is None:
        queue.neighbors(file.parent,cases,None,done)
    return current


async def invoke(profile,digest,operation,*,history_output=None,status_only=False,incident=None,personal=None):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    env = dict(os.environ,P2S_ENROLLMENT=str(profile),P2S_ENROLLMENT_SHA256=digest)
    env.pop("P2S_INCIDENT_ACTION",None)
    if incident:
        env["P2S_INCIDENT_ACTION"]=incident
    extra=[]
    if personal is not None:
        require(incident=="personal" and history_output is None and not status_only,"wrong archive route")
        extra=["--personal-archive",*personal]
    script="managed_stdio.py"
    if history_output is not None:
        script="history_stdio.py"
        env["P2S_HISTORY_OUTPUT"]=str(history_output)
    params = StdioServerParameters(command=sys.executable,
             args=[str(Path(__file__).with_name(script).resolve()),*extra],env=env)
    args = dict(operation_id=operation,enrollment_sha256=digest)
    async with stdio_client(params) as (reader,writer), ClientSession(reader,writer) as session:
        await session.initialize()

        async def call(tool):
            response = await session.call_tool(tool,args)
            require(not response.isError, tool+" failed: "+str(response.content))
            return json.loads(response.content[0].text)

        if incident:
            return await call("workflow_reconcile")
        status = await call("workflow_status")
        if status_only or status["state"] in ("RUNNING","PREPARING") or (
                status["state"]=="HOLD_RECONCILE" and status.get("observation",{}).get("reconciliation")):
            return status
        result = await call("workflow_run")
        while result["state"] in ("QUEUED_ONLY","IN_PROGRESS","RUNNING","PREPARING"):
            await asyncio.sleep(1)
            result = await call("workflow_status")
        return result


async def observe_queue(profiles):
    file,pin,cases,entries=selection(profiles)
    archived=set()
    current=head(file,pin,cases,entries,archived)
    if (file.parent/".fyp.sqlite3").exists():
        queue.verify_owners(file.parent,wf.read(file),pin)
    observations={}
    for name in cases:
        result=await invoke(*entries[name],status_only=True)
        observations[name]={k:result.get(k) for k in
            ("state","reason","case_complete","next_action","observation","scientific_pass")}
    for key in archived:
        observations[key]["administrative"]="ADMIN_ARCHIVED_UNMET"
    require(head(file,pin,cases,entries)==current,"queue moved during observation")
    return dict(head=current,cases=observations,execution_performed=False)


async def supervise(profiles, *, once=False):
    # A comparison has its own local task-keyed journal, never a parent
    # directory enrollment. Its dispatcher alone decides the frozen head.
    comparison = False
    if len(profiles)==1:
        path, digest=profiles[0]
        profile=direct(Path(path).absolute())
        require(sha(profile)==digest, "changed host registration")
        cfg=wf.read(profile)
        comparison="comparison_fyp_sha256" in cfg
    if comparison:
        name=cfg["task"]
        entries={name:(profile,digest,cfg["operation_id"])}
    else:
        spec=selection(profiles)
        entries=spec[-1]
    while comparison or (name := head(*spec)) is not None:
        result = await invoke(*entries[name])
        control = result.get("control") or (result.get("request") or {}).get("control",{})
        if result["state"]=="HOLD_RECONCILE":
            control={}
        print(wf.encode(dict(case=name,state=result["state"],step=control.get("step") or result.get("next_action"),
                             reason=result.get("reason") or control.get("reason"),
                             deadline_ns=control.get("deadline_ns"))),flush=True)
        if comparison and result.get("case_complete"):
            return 0 if result.get("workflow_complete") else 3
        if not comparison and head(*spec)!=name:
            continue
        if once:
            return 3
        if result["state"] in ("RUNNING","PREPARING"):
            await asyncio.sleep(5)
            continue
        deadline = control.get("deadline_ns")
        if control.get("step") not in ("HOLD_EVIDENCE","HOLD_BUDGET") or not deadline:
            return 3
        if time.time_ns()>=deadline:
            return 3
        # No mutex, licence or worker held. No repeated diagnoses or new clock.
        while time.time_ns()<deadline and (comparison or head(*spec)==name):
            await asyncio.sleep(min(60,max(0,(deadline-time.time_ns())/1e9)))
    return 0


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode=cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--profile",nargs=2,metavar=("FILE","SHA256"),action="append")
    mode.add_argument("--pair-audit",nargs=2,metavar=("CONSUMER_REGISTRY","SHA256"),
                      help="Replay a consumed comparison proof on the original host without submitting")
    mode.add_argument("--history",nargs=3,metavar=("PROFILE","SHA256","NEW_RECEIPT"),
                      help="Recompute diagnostics for prior direct runs without issuing a launch permit")
    cli.add_argument("--once",action="store_true",help="return at a hold instead of waiting for expiry")
    cli.add_argument("--status-only",action="store_true",help="workflow_status only for all frozen FYP profiles")
    incident=cli.add_mutually_exclusive_group()
    incident.add_argument("--incident-review",metavar="CASE_DIRECTORY")
    incident.add_argument("--incident-accept",metavar="CASE_DIRECTORY")
    incident.add_argument("--personal-archive",nargs=3,metavar=("CASE_DIRECTORY","REQUEST_SHA256","USER_DECISION_REF"),
                          help="Host-authorized, single ordinary incident only. Never launches a solver.")
    options = cli.parse_args()
    if options.incident_review is not None or options.incident_accept is not None or options.personal_archive:
        if not options.profile or options.once or options.status_only:
            cli.error("incident review requires only the full original profile set")
        file,pin,cases,entries=selection(options.profile)
        name=options.personal_archive[0] if options.personal_archive else options.incident_review or options.incident_accept
        require(name in entries,"unknown incident case")
        action="personal" if options.personal_archive else "accept" if options.incident_accept else "review"
        result=asyncio.run(invoke(*entries[name],incident=action,
                                  personal=options.personal_archive[1:] if options.personal_archive else None))
        print(wf.encode(result))
        raise SystemExit(0 if result["state"]=="ADMIN_ARCHIVED_UNMET" else 3)
    if options.status_only:
        if not options.profile or options.once:
            cli.error("--status-only requires only the complete set of --profile pairs")
        observed=asyncio.run(observe_queue(options.profile))
        print(wf.encode(observed))
        raise SystemExit(3 if any(x["state"].startswith("HOLD") and not x.get("administrative") for x in observed["cases"].values()) else 0)
    if options.pair_audit:
        profile,pin=options.pair_audit
        report=asyncio.run(invoke(Path(os.path.abspath(profile)),pin,"history-"+pin,history_output=""))
        print(wf.encode(report))
        raise SystemExit(0 if report["state"]=="LEGACY_NONOVERLAP_ONLY" else 3)
    if options.history:
        profile,pin,target=options.history
        report=asyncio.run(invoke(Path(os.path.abspath(profile)),pin,"history-"+pin,
                                  history_output=Path(os.path.abspath(target))))
        print(wf.encode(report))
        raise SystemExit(0 if report["state"]=="HISTORY_ANALYZED" else 3)
    else:
        raise SystemExit(asyncio.run(supervise(options.profile,once=options.once)))
