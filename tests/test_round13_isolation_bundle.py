"""Synthetic isolation observations and evidence bundle integrity only."""
import csv
import hashlib
import json
import time
import pytest
from server.isolation_evidence import verify_isolation,PROBES
from server.review_authority import ReviewAuthority,content_digest
from server.unified_acceptance import IDS,FIELDS,route,verify_bundle
from test_readonly_dispatch import store

def test_isolation_actual_evidence_contract(tmp_path):
    cfg={"fixture":True};enrollment={"id":"fixture"};obs={"pid":1,"process_birth_id":"fixture"}
    binding=dict(configuration_sha256=content_digest(cfg),enrollment_sha256=content_digest(enrollment),process=obs)
    index={}
    for name,expected in PROBES.items():
        store(tmp_path,index,name,dict(receipt_id=name,binding=binding,probe=name,actual=expected,
              evidence_class="actual_host",producer_worker="fixture-producer",observation={"synthetic":True},observed_at=time.time()))
    approval=dict(receipt_id="approval",binding=binding,decision="APPROVE_ACTUAL_ISOLATION",probes={k:k for k in PROBES},
                  reviewer_worker="fixture-reviewer",reviewer_role="A07")
    store(tmp_path,index,"approval",approval)
    def verify():
        return verify_isolation(cfg,enrollment,observation=obs,root=tmp_path,index=index,
                authority=ReviewAuthority("fixture",content_digest(index),lambda k,v:True),approval_id="approval")
    assert verify()["status"]=="ISOLATION_EVIDENCE_VERIFIED"
    p=json.loads((tmp_path/"os_write").read_bytes())
    store(tmp_path,index,"os_write",dict(p,actual="ALLOW"))
    with pytest.raises(PermissionError,match="os_write"):
        verify()

def test_unified_evidence_manifest_and_routes(tmp_path):
    r=route({"codex_present":True,"fluent_installed":True})["route"]
    assert r["U10-FLUENT"]=="BLOCKED_PROVIDER_ABSENT"
    assert r["U10-COMSOL"]=="NOT_RUN"
    d=tmp_path/"15-final-verdict";d.mkdir()
    artifact=tmp_path/"log";artifact.write_bytes(b"fixture")
    sha=hashlib.sha256(artifact.read_bytes()).hexdigest()
    rows=[dict(experiment_id=i,host_id="host",run_id="run",target_commit="a"*40,dependency_ids=[],
               input_evidence="",actual_action="",expected_result="",actual_result="",evidence_class="synthetic",
               evidence_path="log",sha256=sha,reviewer=None,status="BLOCKED",blocker_code="fixture",next_action="") for i in IDS]
    index=d/"acceptance-evidence-index.json"
    index.write_text(json.dumps({"results":rows}),encoding="utf-8")
    matrix=d/"experiment-results.csv"
    with matrix.open("w",encoding="utf-8",newline="") as s:
        w=csv.DictWriter(s,fieldnames=FIELDS);w.writeheader();w.writerows(rows)
    manifest=d/"artifact-sha256.json"
    manifest.write_text(json.dumps([dict(path=p.relative_to(tmp_path).as_posix(),sha256=hashlib.sha256(p.read_bytes()).hexdigest(),bytes=p.stat().st_size) for p in (artifact,index,matrix)]),encoding="utf-8")
    def verify():
        return verify_bundle(tmp_path,index,manifest,matrix)
    assert verify()["status"]=="BUNDLE_BYTES_VERIFIED"
    artifact.unlink()
    assert verify()["status"]=="PARTIAL_BUNDLE"
    artifact.write_bytes(b"changed")
    with pytest.raises(ValueError,match="bytes changed"):
        verify()
