"""Optional real Hypothesis stateful tests; CI must install it, local absence is explicit."""
import pytest
pytest.importorskip('hypothesis')
from hypothesis import settings, given, strategies as st
from hypothesis.stateful import RuleBasedStateMachine, rule, invariant as check_invariant
from scripts.verification_state import State, step, invariant, edge_invariant, ACTIONS
from scripts.check_multi_agent_v051 import admit
from test_multi_agent_v051 import fixture, NOW

class CoordinationMachine(RuleBasedStateMachine):
    def __init__(self): super().__init__(); self.s=State()
    @rule(action=st.sampled_from(ACTIONS))
    def act(self,action):
        t=step(self.s,action)
        if t is not None:
            assert edge_invariant(self.s,action,t)
            self.s=t
    @check_invariant()
    def valid(self): assert invariant(self.s)
TestCoordination=CoordinationMachine.TestCase
TestCoordination.settings=settings(max_examples=100,stateful_step_count=50,deadline=None)

@given(st.sampled_from(['active_veto','unresolved_operation']),st.one_of(st.none(),st.just(True),st.text(min_size=1)))
@settings(max_examples=100,deadline=None)
def test_non_false_blockers_never_admit(field,value):
    s=fixture();s[field]=value
    assert admit(s,NOW)['action']!='ADMISSION_CANDIDATE'


# Generate independent caller invocations at the actual shared discovery/request
# boundary. The OS COM adapter is controlled; neither native launch nor task
# identity/recovery is proved by these tests.
@given(st.lists(st.tuples(st.sampled_from(["discover", "request"]),
                          st.sampled_from(["success", "connect", "folder", "task", "run"]),
                          st.sampled_from([0x80070002, 0x80070003, 0x80070005, 0x800706BA, 0x80004005]),
                          st.booleans()), min_size=1, max_size=12))
@settings(max_examples=60, deadline=None)
def test_local_entry_boundary_sequences(calls):
    import sys
    from types import SimpleNamespace
    from unittest.mock import Mock, patch
    from server.local_execution_entry import discover_fixed_action, request_fixed_action
    digest = "4" * 64
    for action, phase, code, wrapped in calls:
        client = Mock()
        scheduler = client.Dispatch.return_value
        folder = scheduler.GetFolder.return_value
        task = folder.GetTask.return_value
        class COMError(OSError):
            hresult = 0x80020009 if wrapped else code
            excepinfo = (0, None, None, None, 0, code) if wrapped else None
        if phase != "success":
            {"connect": scheduler.Connect, "folder": scheduler.GetFolder,
             "task": folder.GetTask, "run": task.Run}[phase].side_effect = COMError()
        modules = {"pywintypes": SimpleNamespace(com_error=COMError),
                   "win32com": SimpleNamespace(client=client), "win32com.client": client}
        with patch.dict(sys.modules, modules):
            if action == "discover":
                report = discover_fixed_action(digest)
            else:
                try:
                    report = request_fixed_action(digest)
                except (PermissionError, FileNotFoundError, RuntimeError) as exc:
                    report = exc.entry_discovery
        expected_run = action == "request" and phase in {"success", "run"}
        assert task.Run.call_count == int(expected_run)
        if expected_run:
            task.Run.assert_called_once_with(None)
        assert report["native_execution"] == "UNVERIFIED"
        if report["status"] != "REGISTERED_ACTION_REQUESTED":
            assert report["task_origin"] == "UNKNOWN"
        if phase in {"connect", "run"}:
            assert report["status"] != "NOT_FOUND_IN_QUERIED_SCOPE"
        if report["status"] == "NOT_FOUND_IN_QUERIED_SCOPE":
            assert phase in {"folder", "task"} and code in {0x80070002, 0x80070003}
        if phase == "run" and action == "request":
            assert report["status"] in {"ACCESS_DENIED", "REQUEST_UNCONFIRMED"}
        if phase in {"folder", "task"} and code in {0x80070002, 0x80070003}:
            assert report["status"] == "NOT_FOUND_IN_QUERIED_SCOPE"
