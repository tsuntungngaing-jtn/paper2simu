"""The local planner consumes evidence, not trial coordinates from an operator."""
from server.seed_research import source_response


def test_signed_response_other_schema():
    doc=dict(target_figure="Table 3")
    payload=dict(residuals=dict(drag="-2",temperature=".2"),blocked="",
                 anchor=dict(roughness=4),
                 eligible=dict(roughness=dict(action="ASSUMPTION",unit="um",bounds=[1,8],
                                              basis="finish uncertainty",evidence="input:roughness")),
                 paper=[dict(page=4,excerpt="Table 3 drag increases with roughness.")])
    def proposals():
        return source_response(payload,doc)["trials"]
    assert proposals()[0]["value"]==6
    payload["residuals"]["drag"]="2"
    assert proposals()[0]["value"]==2.5
    doc["target_figure"]="Table 4"
    assert not proposals()
    doc["target_figure"]="Table 3"
    payload["eligible"]["roughness"]["action"]="SOURCE"
    assert not proposals()
    payload["eligible"]["roughness"]["action"]="ASSUMPTION"
    payload["paper"]=[]
    assert not proposals()
