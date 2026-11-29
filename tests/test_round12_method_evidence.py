import hashlib
import json
from server.method_evidence import verify_method
from server.review_authority import content_digest

def test_raw_bytes_and_independent_approval(tmp_path):
    b=dict(solver_family="fluent",solver_build="future",instance_id="i",provider_id="p",
           provider_build="build",execution_mode="session")
    refs={}
    for kind in ("manual","native_probe","readback"):
        data=b"manual" if kind=="manual" else json.dumps(dict(binding=b,method="read",status="PASS",
             producer_worker="worker",observation={"synthetic":True})).encode()
        (tmp_path/kind).write_bytes(data)
        refs[kind]={"path":kind,"sha256":hashlib.sha256(data).hexdigest()}
    m=dict(binding=b,methods={"read":dict(state="SUPPORTED",manual="fixture",native_probe="PASS",readback="PASS",
           artifacts=refs,**{k+"_sha256":v["sha256"] for k,v in refs.items()})})
    a={"methods":{"read":dict(binding=dict(binding=b,method="read",manifest_sha256=content_digest(m),
         artifacts_sha256=content_digest(refs)),decision="APPROVE_METHOD",producer_worker="worker",
         reviewer_worker="independent",reviewer_role="A07")}}
    def run():
        return verify_method(b,"read",m,a,root=tmp_path,approved_digest=content_digest(a))
    assert run()["raw_evidence_verified"]
    (tmp_path/"readback").write_bytes(b"tampered")
    assert run()["status"]=="BLOCKED"
    a["methods"]["read"]["reviewer_worker"]="worker"
    assert run()["status"]=="BLOCKED"
