import json
import sqlite3
from copy import deepcopy
import pytest
from server import study_history, fluent_round as fr, round_events


def test_recover_bound_native_history(tmp_path):
    h5py=pytest.importorskip("h5py")
    root=tmp_path/".paper2simu-local"/"run-test"
    root.mkdir(parents=True)
    def save(file,data):
        (root/file).write_text(json.dumps(data))
    plan=dict(paper="P",case_id="A",operation_id="op",solver="fluent",iterations=50,version="24.2")
    row=dict(plan,state="CLOSED",folder=str(root),exit_code=0,active_at_close=0,submissions=1,
             ready=dict(pid=12),job_root_pid=11,job_created=10,deadline_ns=30,first_submit_ns=15,
             finished_ns=27,readback=dict(pid=30,raw=[1],iterations_before=50,iterations_after=50,
                                           additional_iterations=0))
    end="!  2 solution is converged"
    ret=dict(iteration_delta=50,iteration_limit=50,at_ns=20,
             telemetry=dict(last_step=2,residual_rows=2,terminal_line=end,subscription="REGISTERED",
                            counters=[dict(source="rp_vars(number-of-iterations)")]))
    row["returned"]=ret
    for n in ("current.cas.h5","result.cas.h5"):
        (root/n).write_bytes(n.encode())
    with h5py.File(root/"result.dat.h5","w") as handle:
        for field in ("energy","continuity"):
            handle["results/residuals/phase-1/"+field+"/iterations"]=[1,2]
    row["input_sha256"]=fr._hash(root/"current.cas.h5")
    row["saved"]={n:fr._hash(root/n) for n in ("result.dat.h5","result.cas.h5")}
    save("plan.json",dict(plan,case_sha256=row["input_sha256"]))
    save("release.json",dict(operation_id="op",deadline_ns=30))
    for n in ("ready","readback","returned"):
        save(n+".json",row[n])
    pair="\n".join(str(root/name) for name in row["saved"])
    (root/"fluent-1.trn").write_text(str(root/"current.cas.h5")+
        "\nHybrid initialization is done.\n1 1 1 1 0:00:01 49\n2 1 1 1 0:00:01 48\n"+end+"\n"+pair)
    (root/"fluent-2.trn").write_text(pair+"\nShutdown Complete.")
    with sqlite3.connect(root.parent/"cases.sqlite3") as db:
        db.execute("CREATE TABLE cases(paper,id,op,data)")
        db.execute("INSERT INTO cases VALUES('p','a','op',?)",(json.dumps(row),))
    assert study_history.corroborate(row)["count"]==2
    for key in ["job_root_pid","job_created","deadline_ns","readback.pid","readback.additional_iterations"]:
        bad=deepcopy(row)
        item=bad["readback"] if "." in key else bad
        item[key.split(".")[-1]]+=1
        assert round_events.describe(bad)["termination"]=="UNKNOWN"
    (root/"fluent-2.trn").write_text(pair+"\n1 1 1 1 0:00:01 49\nShutdown Complete.")
    assert study_history.corroborate(row) is None
