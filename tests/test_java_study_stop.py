import json
from pathlib import Path
import pytest
from server import java_study_stop as j


def sample(folder):
    d = folder / "comsol-test"
    d.mkdir()
    (d/"progress.log").write_bytes(b"0 0 - out\n1 0.01 1e-2 4\n7 0.02 3e-3 9\n")
    return dict(ready=dict(java_pid=42, pid=11, folder=str(d)), exit_code=124,
                active_at_close=0, members=[11,42], submissions=1, deadline_ns=100,
                stop_requested_ns=101)


def test_signed_progress(tmp_path):
    row = sample(tmp_path)
    assert j._observe(tmp_path,row)[0]==7
    for key,value in (("members",[11]),("exit_code",0),("stop_requested_ns",90),
                      ("active_at_close",1),("returned",{}),("submissions",0)):
        with pytest.raises(ValueError):
            j._observe(tmp_path,dict(row,**{key:value}))
    p=tmp_path/"comsol-test/progress.log"
    p.write_bytes(b"1 1.0 1.0 1\n")
    with pytest.raises(ValueError):
        j._observe(tmp_path,row)


def test_boundaries(tmp_path):
    assert "Transient" in j._fixture()
    assert "Stationary" not in j._fixture()
    p=tmp_path/"task.json"
    p.write_text(json.dumps({"revision":{"authorized":False}}))
    with pytest.raises(ValueError):
        j.ensure(p)


def test_fixture_clock():
    class Job:
        def member_pids(self):
            return (1,2)
    row=dict(operation_id="test-only-123",ready=dict(java_pid=2),
             deadline_ns=j.time.time_ns()+60*10**9)
    w=j._FixtureWatch(Job(),row)
    try:
        w.arm()
        assert 0<w.remaining()<=14*10**9
        assert row["submissions"]==1
    finally:
        w.close()
