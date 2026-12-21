from unittest.mock import patch
import test_channel_revision as cht
from test_seed_research import answer, proposal
from server import seed_research as sr, adaptive_repair, research_agent, channel_revision, local_cases, improve_case


def test_exhausted_channel():
    fixture=cht.ChannelRebuild()
    fixture.setUp()
    try:
        t=fixture.t
        (t.f.root/"paper.txt").write_text("Fig. 8. Bulk temperature of a heated channel.")
        t.doc.update(paper_file="paper.txt",target_figure="Fig. 8",solver="fluent",
            improvement=dict(trial_policy="response-v1",research_agent=True,evidence_pivot=True))
        fixture.start()
        def plateau(doc,report,out,note,**kw):
            note["response_policy"]=dict(route="review_definition")
            return note,None,"DIAGNOSE"
        with (patch.object(adaptive_repair,"propose",side_effect=plateau),
              patch.object(research_agent,"consult",return_value=answer(proposal())) as agent,
              patch.object(channel_revision,"command",return_value=fixture.fake),
              patch.object(local_cases,"command",return_value=t.cmd) as solve):
            with patch("server.managed_job.remaining",return_value=1):

                assert improve_case.run(t.task,True)["state"]=="INSUFFICIENT_TIME"
                assert solve.call_count==0 and not channel_revision.command.called
                agent.reset_mock()  # terminal read-only consultation is separate
            result=improve_case.run(t.task,True)
            assert result["state"]=="CONDITIONAL_PASS", (result["state"],result.get("reason"))
            assert result["history"][-1]["axis"]=="base_m"
            assert improve_case.run(t.task,True)["new_submissions"]==0
            assert agent.call_count==solve.call_count==1
    finally:
        fixture.doCleanups()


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
