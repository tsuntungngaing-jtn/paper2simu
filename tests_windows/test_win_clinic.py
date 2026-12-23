"""Windows Job integration. Executed in the required Windows offline job."""
from test_clinic import (
    BODY, fx, lc, patch, pytest, sys,
)


@pytest.mark.parametrize("v",["23.1","23.1.0","24.2","25.2"])
def test_worker(v):
    t=fx.Ordinary()
    t.setUp()
    try:
        t.write(dict(t.plan,version=v))
        script=f"version={v!r}\nlegacy={v.startswith('23.')}\n"+BODY
        cmd=[sys.executable,"-B","-I","-c",script,str(fx.ROOT),"solve",script]
        with patch.object(lc,"command",return_value=cmd) as launch:
            code,(r,)=t.invoke()
            assert code==0 and r["state"]=="CLOSED",r
            assert r["returned"]["iteration_delta"]==3 < r["returned"]["iteration_limit"]
            assert r["readback"]["iterations_before"]==r["readback"]["iterations_after"]==3
            assert r["readback"]["pid"]!=r["ready"]["pid"]
            assert len(r["saved"])==2 and r["readback"]["additional_iterations"]==0
            assert t.invoke()[1][0]["reused"] and launch.call_count==1
    finally:t.doCleanups()
