"""Build the first Fluent input from a resolved task without creating a solver submission."""
import os
import time
from . import channel_revision as builder, local_cases as local, revision_assets as assets
from .science_workflow import encode,read
from .native_reports import compatible
from .version_comparison import check_launch


def ensure(root,plan,asset,model,version):
    env = os.environ
    if (env.get("PAPER2SIMU_EXECUTION_PROFILE")==local.STRICT
            or env.get("PAPER2SIMU_REQUIRE_A04_GATE")=="1"
            or (env.get("PAPER2SIMU_COORDINATION_DB") and env.get("PAPER2SIMU_OPERATION_ID"))):
        raise ValueError("managed tasks retain their original route")
    check_launch(root,plan)
    folder = asset.parent
    if (folder==root or not asset.is_relative_to(root) or asset.resolve()!=asset
            or asset.name!="prepared.cas.h5" or version not in ("23.1","23.1.0","24.2","25.2")
            or plan.get("profile") or plan.get("duct") or not compatible(plan,model,builder.REPORTS)):
        raise ValueError("use a dedicated in-task prepared.cas.h5 and matching channel reports")
    cfg = dict(solver="fluent",model=model,version=version,solve=False)
    if "urf" in plan:
        from .clinic_urf import validate
        cfg["urf"]=plan["urf"]
        validate(cfg)
    if not asset.exists():
        folder.mkdir(parents=True,exist_ok=False)
        assets.immutable(folder/"input.json",encode(cfg).encode())
        builder.build(folder,time.time_ns()+600_000_000_000)
    job = read(folder/"job.json")
    builder.check(folder,cfg,job)
    files = ["input.json","status.json","prepared.cas.h5","channel.msh","job.json"]
    if "cad" in builder.channel.compile_case(model):
        files+=["core.SLDPRT","core.step"]
    hashes = {key:local.fr._hash(folder/key) for key in files}
    if plan.get("case_sha256",hashes[asset.name])!=hashes[asset.name]:
        raise ValueError("different declared case")
    if (folder/"manifest.json").exists():
        manifest = read(folder/"manifest.json")
        if any(manifest["sha256"].get(k)!=v for k,v in hashes.items()):
            raise ValueError("baseline manifest mismatch")
    else:
        assets.immutable(folder/"manifest.json",encode(dict(sha256=hashes,
                           exit_code=job["exit_code"],active_at_close=job["active_at_close"])).encode())
