"""Synthetic schemas reproduce the reported field drift; not vendor schemas."""
import pytest
from server.app_protocol import AppProtocol,ProtocolBlocked

def fixture_schema(legacy):
    def obj(props):
        return {"type":"object","properties":props,"required":list(props),"additionalProperties":False}
    p={"type":{"const":"readOnly"},"networkAccess":{"const":False}}
    if legacy:
        p["access"]=obj({"type":{"const":"restricted"},"includePlatformDefaults":{"const":True},"readableRoots":{"type":"array"}})
    s={"type":"string"}
    return {"definitions":{
        "ThreadStartParams":obj({"cwd":s,"approvalPolicy":{"const":"never"},"sandbox":{"const":"read-only"},"ephemeral":{"const":False}}),
        "TurnStartParams":obj({"threadId":s,"input":{"type":"array"},"approvalPolicy":{"const":"never"},"sandboxPolicy":{"anyOf":[obj(p),{"type":"null"}]}}),
        "ThreadReadParams":obj({"threadId":s,"includeTurns":{"const":True}}),
        "ThreadTurnsListParams":obj({"threadId":s,"limit":{"type":"integer"},"itemsView":{"const":"full"}})}}

def test_reported_schema_drift_never_falls_back():
    with pytest.raises(ProtocolBlocked):
        AppProtocol(fixture_schema(False),"RESTRICTED_ACCESS").turn_start("t","p","/fixture")
    p=AppProtocol(fixture_schema(False),"EXTERNAL_RESTRICTED_READS")
    assert p.turn_start("t","p","/fixture")["sandboxPolicy"]=={"type":"readOnly","networkAccess":False}
    assert "access" in AppProtocol(fixture_schema(True),"RESTRICTED_ACCESS").turn_start("t","p","/fixture")["sandboxPolicy"]
    with pytest.raises(ProtocolBlocked):
        AppProtocol(fixture_schema(False),"permissionProfile")
    schema=fixture_schema(False)
    schema["definitions"]["TurnStartParams"]={"$ref":"https://example.invalid/schema"}
    with pytest.raises(ProtocolBlocked):
        AppProtocol(schema,"EXTERNAL_RESTRICTED_READS")
