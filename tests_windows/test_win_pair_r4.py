"""Offline R4 planning, real signature checks and synthetic vendor processes."""
from server import managed_workflow as m
import pytest
from test_c2 import Ed25519PrivateKey, sign
from test_paired_nu import build, save, fake_command
from server import c4_loop, clinic_approval as a, science_workflow as wf, uncertainty_plan as r4
from server.paired_nu import compare


def test_paired_review_and_signed_execution(tmp_path,monkeypatch):
    paths=build(tmp_path,"23.1")
    monkeypatch.setenv("P2S_R4","1")
    key=Ed25519PrivateKey.generate()
    monkeypatch.setattr(a,"trust",lambda:(key.public_key().public_bytes_raw(),"review","execute"))
    monkeypatch.setattr(r4.agent,"consult",lambda *args,**kw:dict.fromkeys(r4.FIELDS,"review"))
    cmd=fake_command("23.1")
    monkeypatch.setattr(wf.local_cases,"command",lambda mode:cmd)
    for path in paths:
        doc=wf.read(path)
        doc["paper_file"]="input.txt"
        doc["inventory"]={"pages":{"p1":{"evidence":"synthetic"}}}
        save(path,doc)
        paper=path.parent/"input.txt"
        paper.write_text("Synthetic CFD area-weighted pair")
        folder=path.parent/".paper2simu-science"/wf.digest(list(wf.local_cases.identity(doc)[:2]))[:24]
        with pytest.raises(ValueError,match="missing review"):
            wf.run(path,True,True)
        src,=folder.glob("r4-*.json")
        plan=wf.read(src)
        packet=c4_loop.packet(path,folder,plan)
        assert packet["paired_nu"]["contract"]==doc["paired_nu"]
        issue,=[r["request"]["issue"] for r in plan["rows"]]
        assert issue["field"]=="baseline" and issue["paired_nu"]==packet["paired_nu"]
        check=dict(field="baseline",question=issue["question"],domain="metric",status="APPROVED",
                   source_type="CFD",target_type="CFD",locator="p1",basis="synthetic",
                   alternative="other area",falsifier="selection mismatch",next_check="reopen",
                   quantity="Nu ratio",window="steady",unit="1",evidence=paper.name,sha256=a.sha(paper))
        review=folder/("review-"+plan["key"]+".json")
        receipt=dict(plan_sha256=a.sha(src),reviewer="review",executor="execute",checks=[check])
        save(review,dict(receipt,reviewer="execute"))
        with pytest.raises(ValueError,match="independent review"):
            wf.run(path,True,True)
        save(review,receipt)
        for stage in ("BUILD","SOLVE"):
            with pytest.raises(ValueError,match="pending"):
                wf.run(path,True,True)
            req,=[p for p in folder.glob("request-*.json") if wf.read(p)["stage"]==stage]
            assert not (folder/"submitted.json").exists()
            req.with_name(req.name.replace("request-","approval-")).write_bytes(a.encode(sign(wf.read(req),key)))
        host=tmp_path/(doc["case_id"]+".json")
        stamp=m.prepare(path,host,peer=next(p for p in paths if p!=path))
        report=m.Service(host,stamp).work(doc["operation_id"])
        assert report["state"]==("PAIR_PENDING" if path==paths[0] else "PAIR_SCORED"),report
        assert report["baseline_verdict"]=="PAIR_PENDING"
    assert report["comparison"]["nu_ratio"]==.93
    assert compare(*paths)["nu_ratio"]==.93
    paper.write_text("different document")
    save(src,dict(plan,paper_sha256=a.sha(paper)))
    with pytest.raises(ValueError,match="changed submission"):
        compare(*paths)
    (paths[0].parent/"nu-setup.json").write_text("{}")
    with pytest.raises(ValueError,match="setup digest"):
        wf.run(paths[0],True,False)
