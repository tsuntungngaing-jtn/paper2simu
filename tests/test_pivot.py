from test_seed_research import answer, proposal
from server import seed_research as sr


def test_024_sequence_and_004_plateau():
    for scores,keep in [([24.887,25.296,24.779,24.884,24.884],3),([None]*39,34)]:
        h=[dict(point=dict(mesh=i,width=1),decision="KEEP" if i in (0,keep) else "REVERT",
                events=dict(reopen="VERIFIED"),nu_error_pct=x) for i,x in enumerate(scores)]
        fields={k:dict(action="ASSUMPTION",bounds=[0,2],evidence="input:"+k) for k in h[0]["point"]}
        eligible,_=sr.independent(fields,h,"")
        assert list(eligible)==["width"]
        payload=dict(anchor=h[keep]["point"],eligible=eligible)
        def item(x):
            return proposal(x,field="width",evidence="input:width")
        point,_,reject=sr.select(answer(item(1.001),item(1.2)),payload,h,dict(evidence_pivot=True))
        assert reject and point==dict(mesh=keep,width=1.2)
        h[-1]["events"]["reopen"]="UNKNOWN"
        assert not sr.independent(fields,h,"")[0]
