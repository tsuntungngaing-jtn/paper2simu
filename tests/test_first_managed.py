"""Portable first-registration, discovery and version boundaries. No vendor startup."""
import json
from types import SimpleNamespace
from unittest.mock import MagicMock
import pytest
from server import cli, vendor_connect as vc, standalone, fyp_managed, clinic_urf, native_reports


def test_generic_host_inventory(tmp_path,monkeypatch,capsys):
    monkeypatch.setattr(vc.sys,"platform","win32")
    monkeypatch.setattr(vc.socket,"gethostname",lambda:"NEW-STATION")
    monkeypatch.setattr(standalone,"discover",lambda root:tmp_path)
    monkeypatch.setattr(standalone,"version",lambda path:(6,4,0,293))
    executable=tmp_path/"fluent/ntbin/win64/fluent.exe"
    executable.parent.mkdir(parents=True)
    executable.touch()
    monkeypatch.setenv("AWP_ROOT252",str(tmp_path))
    monkeypatch.setattr(vc,"isolated_api",lambda:dict(api=None))
    assert cli.native(["connect"])==0
    result=json.loads(capsys.readouterr().out)
    assert result["route"]=="DISCOVERED" and result["production"]=="NOT_RUN"
    assert result["connection"]=="NOT_RUN" and result["enrollment"]=="NOT_CHECKED"
    assert result["candidates"][0]["version"]=="6.4.0.293"
    assert result["candidates"][1]["version"]=="25.2" and result["isolated_worker"]["api"] is None
    assert vc.main(SimpleNamespace(root=None,open=str(tmp_path/"refused")))==2
    assert not (tmp_path/"refused").exists()


def test_first_cannot_relabel_existing_case(tmp_path):
    item=dict(case_id="Re100",operation_id="one",admission="first-managed-v1")
    spec=dict(round_id="first",paper="paper",cases={"one":item})
    parent=tmp_path/"round"
    parent.mkdir()
    fyp_managed.claim_round(parent,spec,"original")
    fyp_managed.claim_round(parent,spec,"original")
    renamed=dict(item,case_id=" re100 ",operation_id="two")
    other=dict(spec,round_id="second",cases={"renamed":renamed})
    with pytest.raises(ValueError,match="case already registered"):
        fyp_managed.claim_round(parent,other,"other")
    renamed["case_id"]="Re1000"
    fyp_managed.claim_round(parent,other,"different")


def test_252_release_and_ewt():
    class Version:
        value="25.2.0"
        def __str__(self):
            return "Ansys Fluent 2025 R2"
    assert clinic_urf.release(Version())=="25.2.0"
    Version.value="24.2.0"
    assert clinic_urf.release(Version()) not in clinic_urf.ALIASES["25.2"]
    settings=MagicMock()
    v=settings.setup.models.viscous
    v.model.get_state.return_value="k-epsilon"
    v.k_epsilon_model.get_state.return_value="realizable"
    treatment=v.near_wall_treatment.wall_treatment
    treatment.is_active.return_value=True
    plan=dict(version="25.2",viscous="realizable-ke-ewt")
    treatment.get_state.return_value="standard-wall-functions"
    with pytest.raises(ValueError,match="enhanced wall"):
        native_reports.verify(settings,plan)
    treatment.get_state.return_value="enhanced-wall-treatment"
    native_reports.verify(settings,plan)
    treatment.is_active.return_value=False
    with pytest.raises(ValueError,match="enhanced wall"):
        native_reports.verify(settings,plan)
