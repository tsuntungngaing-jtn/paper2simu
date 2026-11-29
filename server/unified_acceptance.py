"""Unified multi-host evidence contract. Integrity is not independent approval."""
import csv
import hashlib
import json
import platform
import shutil
import sys
import os
from pathlib import Path
from collections import Counter

IDS=tuple("U%02d"%i for i in range(1,10))+("U10-COMSOL","U10-FLUENT")+tuple("U%02d"%i for i in range(11,16))
STATUSES={"PASS","FAIL","BLOCKED","NOT_RUN"}
FIELDS=("experiment_id","host_id","run_id","target_commit","dependency_ids","input_evidence","actual_action",
        "expected_result","actual_result","evidence_class","evidence_path","sha256","reviewer","status","blocker_code","next_action")

def local_hints():
    """Read-only installation hints; no process launch, credentials or grant."""
    return {"host_id":platform.node(),"os":platform.platform(),"python":sys.version.split()[0],
            "codex_executable":shutil.which("codex"),"node_executable":shutil.which("node"),
            "comsol_executable":shutil.which("comsol"),"comsol_root_configured":bool(os.getenv("COMSOL_ROOT")),
            "ansys_installation_hint_names":sorted(k for k in os.environ if k.startswith("AWP_ROOT")),
            "classification":"INSTALLATION_HINTS_ONLY","native_execution_authorized":False}

def route(profile):
    """Evidence-based proposal; absence is NOT_RUN, missing permission BLOCKED."""
    out={i:"READY_FOR_OFFLINE_CHECK" for i in ("U01","U09","U12","U14")}
    out["U02"]="READY_FOR_DIAGNOSTIC" if profile.get("codex_present") is True else "NOT_RUN"
    for i in ("U03","U04","U05","U06","U07","U08"):
        out[i]="VERIFY_DEPENDENCIES_AND_APPROVAL" if profile.get("codex_present") is True else "NOT_RUN"
    for family in ("comsol","fluent"):
        out["U10-"+family.upper()]=("VERIFY_NATIVE_PERMISSIONS_AND_METHODS" if profile.get(family+"_provider_present") is True
            else "BLOCKED_PROVIDER_ABSENT" if profile.get(family+"_installed") is True else "NOT_RUN")
    out["U11"]="VERIFY_ISOLATED_NATIVE_STOP_AND_AUTHORIZATION" if any(profile.get(f+"_provider_present") is True for f in ("comsol","fluent")) else "NOT_RUN"
    out["U13"]="VERIFY_ACTUAL_DUAL_HOST_ADMISSION" if profile.get("second_host_enrolled") is True and profile.get("coordinator_enrolled") is True else "LOCAL_FIXTURE_ONLY"
    out["U15"]="CENTRAL_REVIEW_REQUIRED"
    return {"route":out,"native_execution_authorized":False,"merge_authorized":False}

def _file(root,name):
    p=Path(name)
    if p.is_absolute() or ".." in p.parts:
        raise ValueError("artifact outside evidence root")
    full=(root/p).resolve()
    if not full.is_relative_to(root):
        raise ValueError("artifact outside evidence root")
    return full

def verify_bundle(root,index_file,manifest_file,csv_file):
    root=Path(root).resolve(strict=True)
    index=json.loads(Path(index_file).read_bytes())
    manifest=json.loads(Path(manifest_file).read_bytes())
    rows=index["results"]
    if not isinstance(rows,list) or len(rows)!=len(IDS) or {r["experiment_id"] for r in rows}!=set(IDS):
        raise ValueError("exact U01-U15 with split U10 required")
    if any(not set(FIELDS).issubset(r) or r["status"] not in STATUSES for r in rows):
        raise ValueError("invalid unified experiment record")
    identity={(r["target_commit"],r["host_id"],r["run_id"]) for r in rows}
    if len(identity)!=1:
        raise ValueError("mixed commit/host/run")
    commit,host,run=next(iter(identity))
    if not isinstance(commit,str) or len(commit)!=40 or any(c not in "0123456789abcdef" for c in commit) or not host or not run:
        raise ValueError("invalid frozen identity")
    from graphlib import TopologicalSorter
    deps={r["experiment_id"]:r["dependency_ids"] for r in rows}
    if any(not isinstance(v,list) or len(v)!=len(set(v)) or not set(v).issubset(IDS) for v in deps.values()):
        raise ValueError("invalid dependency reference")
    tuple(TopologicalSorter(deps).static_order())
    entries={}
    missing=[]
    for item in manifest:
        name=item["path"]
        if name in entries:
            raise ValueError("duplicate artifact path")
        path=_file(root,name)
        expected=item["sha256"]
        if not isinstance(expected,str) or len(expected)!=64 or any(c not in "0123456789abcdef" for c in expected):
            raise ValueError("invalid artifact digest")
        entries[name]=expected
        if not path.is_file():
            missing.append(name);continue
        data=path.read_bytes()
        if hashlib.sha256(data).hexdigest()!=expected or len(data)!=item["bytes"]:
            raise ValueError("artifact bytes changed: "+name)
    for source,name in ((index_file,"15-final-verdict/acceptance-evidence-index.json"),(csv_file,"15-final-verdict/experiment-results.csv")):
        if name not in entries or hashlib.sha256(Path(source).read_bytes()).hexdigest()!=entries[name]:
            raise ValueError("supplied report not bound to manifest: "+name)
    for r in rows:
        name=r["evidence_path"]
        if name:
            if entries.get(name)!=r["sha256"]:
                raise ValueError("index/manifest mismatch: "+r["experiment_id"])
        elif r["status"]=="PASS":
            raise ValueError("PASS missing evidence")
    with Path(csv_file).open(encoding="utf-8-sig",newline="") as stream:
        csv_rows=list(csv.DictReader(stream))
    if len(csv_rows)!=len(IDS) or {r["experiment_id"] for r in csv_rows}!=set(IDS):
        raise ValueError("CSV experiment matrix mismatch")
    by_id={r["experiment_id"]:r for r in rows}
    for r in csv_rows:
        for field in ("host_id","run_id","target_commit","status","evidence_class","evidence_path","sha256","blocker_code"):
            if r.get(field)!=str(by_id[r["experiment_id"]][field] or ""):
                raise ValueError("CSV/index mismatch: "+r["experiment_id"]+" "+field)
    return {"status":"BUNDLE_BYTES_VERIFIED" if not missing else "PARTIAL_BUNDLE",
            "target_commit":commit,"host_id":host,"run_id":run,"counts":dict(Counter(r["status"] for r in rows)),
            "manifest_entries":len(entries),"missing_files":missing,
            "independent_approval_verified":False,"native_execution_authorized":False,"merge_authorized":False}
