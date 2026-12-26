import json
import math
from collections import Counter
import pytest
from server import tube_input as tube


def test_tube(tmp_path):
    table=tmp_path/"targets.csv"
    table.write_text("Re,Nu\n10000,99\n20000,110\n")
    source=tmp_path/"source.json"
    cfg=dict(frozen_csv=str(table),frozen_sha256=tube.sha(table),diameter_m=.01,length_m=1.,
             rho=1000,mu=.001,core=4,axial=3,rings=4,first_layer_m=1e-5)
    source.write_text(json.dumps(cfg))
    out=tmp_path/"input"
    result=tube.prepare(source,tube.sha(source),out)
    assert [c["velocity_m_s"] for c in result["cases"]]==[1,2] and result["submissions"]==0
    points,cells,edges,area=tube.section(.005,4,4,1e-5)
    assert .95<area/(math.pi*.005**2)<1 and len(cells)==80
    for (a,b),(c,d) in edges.items():
        if not d:
            assert math.hypot(*points[a])==pytest.approx(.005)
    faces=Counter()
    for line in (out/"tube.msh").read_text().splitlines():
        if not line.startswith(("(",")")) and len(line.split())==6:
            a,b,c,d,left,right=[int(v,16) for v in line.split()]
            assert len({a,b,c,d})==4 and 0<left<=240 and 0<=right<=240 and left!=right
            faces[left]+=1
            if right:faces[right]+=1
    assert faces==Counter({i:6 for i in range(1,241)})
    table.write_text("Re,Nu\n50000,10\n")
    with pytest.raises(ValueError,match="frozen"):
        tube.prepare(source,tube.sha(source),tmp_path/"other")
