"""Synthetic temperatures and setup exports. Real Job, journal and two reopen processes."""
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
import test_local_cases as fx
from server import paired_nu as nu
from server import science_workflow as wf


def save(path, data):
    path.write_text(json.dumps(data))


def build(root, version):
    common = dict(version=version, U_m_s=1, Re=129.75, q_W_m2=50, Aw_m2=2, Dh_m=0.01,
                  kf_W_mK=0.5, properties={"fluid": "synthetic"}, boundary={"wall": "flux"},
                  Tw="heated-area-mean-K", Tf="fluid-volume-mean-K")
    spec = dict(paper="synthetic", source="Fig16a", reference=.93, common=common,
                formula="area-corrected-nu-v1", members={})
    paths = []
    for role, area in (("H0", 2), ("smooth", 1.86)):
        d = root / role
        d.mkdir()
        paths.append(d / "task.json")
        case = d / "model.cas.h5"
        case.write_bytes(role.encode())
        member = dict(case_id=role, operation_id="job-"+role, case_sha256=nu.sha(case),
                      Tw="surface", Tf="volume", heater="heater", fluid="fluid",
                      contact=["face-"+role], Acon_m2=area)
        setup = d / "nu-setup.json"
        save(setup, dict(case_sha256=nu.sha(case), role=role, common=common, Acon_m2=area,
                         contact=member["contact"], reports={
                             "surface": ["area-weighted-average", "heater", "K"],
                             "volume": ["volume-average", "fluid", "K"]}))
        spec["members"][role] = dict(member, review_sha256=nu.sha(setup))
        save(d/"plan.json", dict(case_id=role, operation_id=member["operation_id"],
             paper=spec["paper"], solver="fluent", version=version, case=case.name,
             reports=["surface", "volume"], case_sha256=nu.sha(case), iterations=5, nu_role=role))
    for path in paths:
        save(path, dict(paper=spec["paper"], case_id=path.parent.name,
             operation_id="job-"+path.parent.name, plan="plan.json", physics=common["boundary"],
             paired_nu=spec, model={"required":["wall"],"built":{"wall":"fixture"}}))
    return paths


def fake_command(version, stream=False):
    script = fx.FLUENT.replace("session.rp_vars.return_value=12", """
session.rp_vars.side_effect=[0,3] if sys.argv[2]=="solve" else [3,3]
def register(cb):
    session.settings.solution.run_calculation.iterate.side_effect=lambda **kw: cb("! 3 solution is converged")
    return 1
session.transcript.register_callback.side_effect=register
role=Path("current.cas.h5").read_bytes()
""").replace('{"bulk":[298]}','{"surface":[310],"volume":[300]}')
    script = script.replace("b'fake case'", "b'case'+role").replace("b'fake data'", "b'data'+role")
    if version == "23.1":
        script = script.replace('"24.2"', '"23.1.0"').replace(
            'patch.object(w,"command"', 'patch.object(w.fr,"launch",return_value=session),patch.object(w.fr,"command"')
        script = script.replace("assert api.launch_fluent.call_args.kwargs['ui_mode']=='no_gui'", "pass")
    if stream:
        script = script.replace("[0,3]", "[None,None]").replace(
            'cb("! 3 solution is converged")',
            '[cb(str(i)+" 1 1 1 0:00:01 "+str(5-i)) for i in range(1,4)] and cb("! 3 solution is converged")')
    return [sys.executable, "-B", "-I", "-c", script, str(fx.ROOT), "solve", script]


@pytest.mark.skipif(os.name != "nt", reason="Windows Job")
@pytest.mark.parametrize("version,stream", [("23.1",False), ("24.2",False), ("23.1",True)])
def test_real_jobs_fake_vendors(tmp_path, version, stream):
    paths = build(tmp_path, version)
    with patch.object(nu.local_cases, "command", return_value=fake_command(version, stream)) as launches:
        for path in paths:
            report, _ = wf.run(path, True, True)
            assert report["verdict"] == "PAIR_PENDING", report["next"]
        assert launches.call_count == 2
        result = nu.compare(*paths)
        assert result["metric_status"] == "PASS" and result["nu_ratio"] == .93
        with pytest.raises(ValueError):
            nu.compare(*reversed(paths))
        folder, = (paths[1].parent/".paper2simu-local").glob("run-*")
        if stream:
            row, = nu.local_cases.run(paths[1].parent/"plan.json", status=True)
            assert nu.clinic_reconcile.inspect(row, folder)["classification"]=="HOLD_RECONCILE"
        readback = folder/"readback.json"
        original = readback.read_bytes()
        save(readback, dict(wf.read(readback), raw={"surface":[301], "volume":[300]}))
        with pytest.raises(ValueError):
            nu.compare(*paths)
        readback.write_bytes(original)
        (folder/"result.dat.h5").write_bytes(b"other solution")
        with pytest.raises(ValueError):
            nu.compare(*paths)
        assert launches.call_count == 2


@pytest.mark.parametrize("fault", ["Re", "identity", "shadow", "area", "report", "dataset"])
def test_preflight(tmp_path, fault):
    path, _ = build(tmp_path, "23.1")
    doc = wf.read(path)
    spec = doc["paired_nu"]
    member = spec["members"]["H0"]
    if fault == "Re":
        spec["common"]["Re"] = 130
    elif fault == "identity":
        member["operation_id"] = "wrong"
    elif fault == "shadow":
        member["contact"].append("wall-shadow")
    elif fault == "area":
        member["Acon_m2"] = 1
    elif fault == "report":
        member["Tw"], member["Tf"] = member["Tf"], member["Tw"]
    else:
        member["case_sha256"] = "0"*64
    save(path, doc)
    with patch.object(nu.local_cases, "command", side_effect=AssertionError), pytest.raises(ValueError):
        wf.run(path, True, True)


@pytest.mark.parametrize("bad", [None, 0, -1, float("nan"), float("inf"), True])
def test_denominator(tmp_path, bad):
    paths = build(tmp_path, "23.1")
    spec = wf.read(paths[1])["paired_nu"]
    member = spec["members"]["smooth"]
    with pytest.raises(ValueError):
        nu._nu(spec["common"], dict(member, Acon_m2=bad), {"surface":310, "volume":300})
    with pytest.raises(ValueError):
        nu._nu(spec["common"], member, {"surface":300, "volume":300})
    with pytest.raises((ValueError, KeyError)):
        nu.compare(*paths)


def test_strict_boundary():
    from fractions import Fraction
    for value in (7905, 10695):
        assert nu._score({"reference":.93}, Fraction(value), Fraction(10000), "a","b")["metric_status"]=="FAIL"
    with pytest.raises(ValueError):
        nu._score({"reference":.93}, Fraction(1), Fraction(0), "a","b")


@pytest.mark.skipif(os.name != "nt", reason="Windows Job")
def test_unconfirmed_limit_not_a_scientific_pass(tmp_path):
    path, _ = build(tmp_path, "24.2")
    doc = wf.read(path)
    del doc["paired_nu"]
    doc["metrics"] = {"surface":dict(reference=100, definition="heater", unit="K", source="test")}
    save(path, doc)
    cmd = fake_command("24.2")
    script = cmd[-1].replace("[0,3]", "[0,5]").replace("[3,3]", "[5,5]").replace(
        "! 3 solution is converged","limit reached")
    cmd[4] = cmd[-1] = script
    with patch.object(nu.local_cases, "command", return_value=cmd):
        report, _ = wf.run(path, True, True)
    assert report["native_state"] == "CLOSED"
    assert report["verdict"] == "REVIEW"
    assert report["review_handoff"]["action"] == "DIAGNOSE_CONVERGENCE"
    assert report["review_handoff"]["failed_metrics"] == []
