import json
import time
import sys

import pytest
from server import study_stop, case_revision

TRACE = """Hybrid initialization is done.
  iter continuity x-velocity y-velocity z-velocity energy k epsilon time/iter
""" + "".join("  %d " % n + " 1.1234e-02" * 7 + " 0:02:06 158\n" for n in (1, 2))


def test_not_initialization():
    assert study_stop.iteration(TRACE) == 2
    assert not study_stop.iteration(TRACE.split("\n", 1)[1])
    assert not study_stop.iteration(TRACE.replace("continuity", ""))
    assert not study_stop.iteration(TRACE.replace("  1 ", ""))


@pytest.mark.parametrize("worker,code,valid", [(2, 124, True), (3, 124, False), (2, 0, False)])
@pytest.mark.parametrize("route", ["24.2","23.1"])
def test_stop_receipt(tmp_path, worker, code, valid, route, monkeypatch, request):
    import win32job
    from server.windows_job import OwnedJob
    from server import vendor_connect
    monkeypatch.setattr(vendor_connect,"PC8","FIXTURE23")
    monkeypatch.setattr(study_stop.socket,"gethostname",lambda: "FIXTURE23" if route=="23.1" else "FIXTURE24")
    directory = tmp_path / "stop-drill"
    directory.mkdir()
    (directory/"sample.trn").write_text(TRACE)
    fixture=OwnedJob([sys._base_executable,"-I","-c","import time; time.sleep(30)"],
                     str(directory),before_create=lambda:None)
    request.addfinalizer(fixture.close)
    pid=fixture.pid if worker==2 else -1
    (directory/"ready.json").write_text(json.dumps(dict(pid=pid, version=route)))
    plan = dict(solver="fluent", version=route)
    (tmp_path/"plan.json").write_text(json.dumps(plan))
    task = tmp_path/"task.json"
    task.write_text(json.dumps(dict(revision=dict(reason="test", input_sha256="new",
        authorized=True, parent_sha256="base", stop_receipt="stop-drill/stop.json"))))
    deadline = time.time_ns() + 30 * 10**9
    base = dict(folder=str(tmp_path), paper="p", case_id="c", operation_id="op",
                input_sha256="base", deadline_ns=deadline, first_submit_ns=22,
                job_root_pid=10, job_created=1)
    if code==0:
        monkeypatch.setattr(fixture,"terminate",lambda:win32job.TerminateJobObject(fixture.job,0))

    def run():
        study_stop.supervise(fixture, directory, "drill-op", base, deadline)

    if not valid:
        with pytest.raises(ValueError):
            run()
        assert not (directory/"stop.json").exists()
        return
    run()
    proof = case_revision.request(tmp_path, task, plan, base, "new")
    assert proof["stop_job"] == str(fixture.pid)
    with pytest.raises(ValueError):
        case_revision.request(tmp_path, task, plan, dict(base, deadline_ns=deadline+1), "new")
