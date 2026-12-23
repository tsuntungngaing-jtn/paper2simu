import json
from zipfile import ZipFile

import pytest

from server import mph_history as nh
from scripts.native_history import main


def model(tmp_path, xml, name="example.mph"):
    path = tmp_path / name
    with ZipFile(path, "w") as arc:
        arc.writestr("dmodel.xml", xml)
        arc.writestr("../never-extract", b"untrusted")
    return path


def history(*commands):
    return "<Model>\n" + "\n".join(
        f'<actions T="0">t(s("{target}")) m(s("{method}")) {args}</actions>'
        for target, method, args in commands
    ) + "\n</Model>"


def test_snapshot_before_later_change_and_common_ancestry(tmp_path):
    actions = [
        ("/param", "set", 's("Re") s("500")'),
        ("/component/c/geom/g/feature/rib", "active", "b(false)"),
        ("/component/c/cpl/mx/selection[g]", "named", 's("water")'),
        ("/component/c/expr/var", "set", 's("dp") s("mx(p)-mn(p)")'),
        ("/batch/feature/p1", "run", 's("compute")'),
        ("/result/numerical/n1", "setResult", ""),
    ]
    files = [model(tmp_path, history(*actions, ("/component/c/expr/var", "set", value)),
                   f"{i}.mph") for i, value in enumerate(['s("dp") s("pin-pout")', "other", "third"])]
    report = nh.inspect_history(files)
    assert report["scope"] == "DIAGNOSTIC_ONLY"
    assert not report["warnings"]
    compute, evaluation = report["snapshots"].values()
    assert compute["kind"] == "compute" and compute["through"] == 5
    assert evaluation["kind"] == "evaluation" and evaluation["through"] == 6
    assert compute["origins"] == [{"source": i, "line": 6} for i in range(3)]
    assert len({s["sha256"] for s in report["sources"]}) == 3
    for source in report["sources"]:
        earlier = source["actions"][:compute["through"]]
        assert [(a["target"], a["method"], a["args"]) for a in earlier] == actions[:5]
    assert not (tmp_path.parent / "never-extract").exists()


def test_different_histories_not_collapsed(tmp_path):
    paths = [model(tmp_path, history(("/param", "set", f's("Re") s("{i}")'),
                                     ("/study/std", "run", "")), f"{i}.mph") for i in (100, 500)]
    assert len(nh.inspect_history(paths)["snapshots"]) == 2


def test_opaque_and_missing_are_not_results(tmp_path, monkeypatch, capsys):
    path = model(tmp_path, "<Model><actions>unknown()</actions></Model>")
    monkeypatch.setattr("sys.argv", ["native_history.py", str(path)])
    main()
    report = json.loads(capsys.readouterr().out)
    assert not report["snapshots"] and len(report["warnings"]) == 2
    assert report["sources"][0]["actions"][0]["opaque"] == "unknown()"


@pytest.mark.parametrize("xml", ["<!DOCTYPE Model><Model/>", "<Model>", "<actions><a/></actions>"])
def test_reject_unsafe_or_invalid_xml(tmp_path, xml):
    with pytest.raises(ValueError):
        nh.inspect_history([model(tmp_path, xml)])


def test_duplicate_and_limits(tmp_path, monkeypatch):
    path = model(tmp_path, "<Model/>")
    monkeypatch.setattr(nh, "MAX_XML", 3)
    with pytest.raises(ValueError):
        nh.inspect_history([path])
    with pytest.warns(UserWarning), ZipFile(path, "a") as archive:
        archive.writestr("dmodel.xml", "<Model/>")
    with pytest.raises(ValueError, match="one root"):
        nh.inspect_history([path])
