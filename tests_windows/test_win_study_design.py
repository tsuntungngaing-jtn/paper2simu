"""Windows Job integration. Executed in the required Windows offline job."""
from test_study_design import (
    Path, configure, invoke, java, local, patch, wf,
)


def test_workflow(java):
    t=java
    configure(t,"Fig. 8\nHeat transfer in the duct")
    t.doc["improvement"]["parameter_learning"]="study-v2"
    t.baseline()
    with patch.object(local,"command",return_value=t.cmd) as launch:
        r=invoke(t)
        assert r["new_submissions"]>0
        assert wf.read(Path(r["decisions"][0]))["design"]["worst"]
        assert invoke(t)["new_submissions"]==0 and launch.call_count==r["new_submissions"]
