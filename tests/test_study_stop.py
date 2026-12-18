import json
import time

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


class Fixture:
    pid = 1
    created_at = 0.5
    code = 124
    live = True

    def resume(self):
        pass

    def active(self):
        return int(self.live)

    def terminate(self):
        self.live = False

    def member_pids(self):
        return [1, 2]

    def exit_code(self):
        return self.code


@pytest.mark.parametrize("worker,code,valid", [(2, 124, True), (3, 124, False), (2, 0, False)])
def test_stop_receipt(tmp_path, worker, code, valid):
    directory = tmp_path / "stop-drill"
    directory.mkdir()
    (directory/"sample.trn").write_text(TRACE)
    (directory/"ready.json").write_text(json.dumps(dict(pid=worker, version="24.2")))
    plan = dict(solver="fluent", version="24.2")
    (tmp_path/"plan.json").write_text(json.dumps(plan))
    task = tmp_path/"task.json"
    task.write_text(json.dumps(dict(revision=dict(reason="test", input_sha256="new",
        authorized=True, parent_sha256="base", stop_receipt="stop-drill/stop.json"))))
    deadline = time.time_ns() + 30 * 10**9
    base = dict(folder=str(tmp_path), paper="p", case_id="c", operation_id="op",
                input_sha256="base", deadline_ns=deadline, first_submit_ns=22,
                job_root_pid=10, job_created=1)
    fixture = Fixture()
    fixture.code = code

    def run():
        study_stop.supervise(fixture, directory, "drill-op", base, deadline)

    if not valid:
        with pytest.raises(ValueError):
            run()
        assert not (directory/"stop.json").exists()
        return
    run()
    proof = case_revision.request(tmp_path, task, plan, base, "new")
    assert proof["stop_job"] == "1"
    with pytest.raises(ValueError):
        case_revision.request(tmp_path, task, plan, dict(base, deadline_ns=deadline+1), "new")
