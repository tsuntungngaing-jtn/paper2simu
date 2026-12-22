"""Independent reopen to scoring. Synthetic SDK only, no solver or release."""
import os, sys
from unittest.mock import MagicMock, patch
import pytest
from server import fluent_round as fr, local_workers, score_binding, science_review


@pytest.mark.parametrize("ver,label,exact",[
    ("23.1","Ansys Fluent 2023 R1","23.1.0"),
    ("24.2","Ansys Fluent 2024 R2","24.2.0")])
@pytest.mark.parametrize("variant",["enum","label","patch"])
def test_reopen_score(tmp_path,monkeypatch,ver,label,exact,variant):
    import os
    if os.name != "nt":
        from contextlib import contextmanager
        @contextmanager
        def locked_fixture(path):
            before = path.read_bytes()
            try:
                yield
            finally:
                assert path.read_bytes() == before
        monkeypatch.setattr("server.windows_job.lock_input", locked_fixture)
    class Observed:
        value=exact if variant=="enum" else exact[:-1]+"1"
        def __str__(self):
            return label
    monkeypatch.chdir(tmp_path)
    session=MagicMock()
    session.get_fluent_version.return_value=label if variant=="label" else Observed()
    session.rp_vars.return_value=12
    session.settings.solution.report_definitions.compute.return_value=[dict(bulk=[300,0])]
    plan=dict(case_id="synthetic",paper="synthetic",operation_id="check",solver="fluent",
              version=ver,reports=["bulk"],case_sha256="1"*64)
    plan["report_map"]=dict(bulk=dict(kind="fluid_temperature",zones=["water"],unit="K"))
    native=session.settings.solution.report_definitions.volume["bulk"]
    native.report_type.get_state.return_value="volume-average"
    native.field.get_state.return_value="temperature"
    getattr(native,"zone_names" if ver=="23.1" else "cell_zones").get_state.return_value=["water"]
    fr.publish(tmp_path/"plan.json",plan)
    pair={}
    for name in ("result.cas.h5","result.dat.h5"):
        (tmp_path/name).write_bytes(b"synthetic")
        pair[name]=fr._hash(tmp_path/name)
    fr.publish(tmp_path/"saved.json",pair)
    fr.publish(tmp_path/"observed.json",{})
    api=MagicMock()
    api.launch_fluent.return_value=session
    mods={"ansys":MagicMock(),"ansys.fluent":MagicMock(),"ansys.fluent.core":api}
    mods["ansys"].fluent.core=api
    with patch.dict(sys.modules,mods),patch.object(fr,"launch",return_value=session):
        if variant!="enum":
            with pytest.raises(ValueError,match="unexpected Fluent version"):
                local_workers.worker("reopen")
            session.settings.file.read_case_data.assert_not_called()
            return
        local_workers.worker("reopen")
    session.settings.solution.run_calculation.iterate.assert_not_called()
    data=fr.read(tmp_path/"readback.json")
    assert data["additional_iterations"]==0
    data.update(iteration_evidence="MEASURED_ZERO")
    row=dict(plan,readback=data,job_root_pid=os.getpid()+1,input_sha256=plan["case_sha256"],
             state="CLOSED",submissions=1,active_at_close=0,exit_code=0)
    metric=dict(formula="fluid_temperature",unit="K",source="synthetic",definition="volume mean",
                reference=300,inputs=dict(fluid=dict(report="bulk",unit="K",selection="fluid")))
    doc=dict(score_context=score_binding.context(plan),metrics=dict(Tf=metric))
    scores,notes=science_review.checked_scores(doc,row,dict(save="VERIFIED",termination="CONVERGED"))
    assert scores["Tf"]["status"]=="PASS",notes
    assert data["version"]==exact and data["version_display"]==label
