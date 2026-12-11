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


# DT-020 MB06: independently model the original native operation suffix.
# This is deliberately NOT the complete A01 raw-input journey. Reuse the
# existing enrolled production composition and real stores, with only its
# documented controlled OS/provider/vendor boundaries. Do not mock the
# coordinator except to inject the explicit release-write failure.
from hypothesis.stateful import precondition


class OriginalNativeSettlementMachine(RuleBasedStateMachine):
    def __init__(self):
        super().__init__()
        from test_ua_production_host import ProductionComposition
        self.fixture = ProductionComposition(
            "test_production_composition_wait_sign_solve_reopen_resume")
        self.added_fixture = True
        try:
            self.fixture.setUp()
        except BaseException:
            self.fixture.doCleanups()
            raise
        self.phase = "READY"
        self.original_job = None
        self.original_summary = None

    def teardown(self):
        self.fixture.doCleanups()

    def remember(self):
        from pathlib import Path
        f = self.fixture
        self.original_job = f.c.get(operation_id="op")["job_id"]
        self.original_summary = Path(
            f.project["cases"][0]["trials"][0]["summary_path"]).read_bytes()

    @precondition(lambda self: self.phase == "READY")
    @rule()
    def normal_completion(self):
        assert self.fixture.execute(launch=True)["status"] == "APPROVED_CASES_COMPLETED"
        self.remember()
        self.phase = "SETTLED"

    @precondition(lambda self: self.phase == "READY")
    @rule()
    def lose_release_write(self):
        from unittest.mock import patch
        from server.coordination import Coordinator
        with patch.object(Coordinator, "release",
                          side_effect=OSError("controlled lost release")):
            with pytest.raises(OSError, match="controlled lost release"):
                self.fixture.execute(launch=True)
        self.remember()
        self.phase = "TERMINAL_UNRELEASED"

    @precondition(lambda self: self.phase == "TERMINAL_UNRELEASED")
    @rule()
    def reject_changed_original_summary(self):
        from pathlib import Path
        f = self.fixture
        path = Path(f.project["cases"][0]["trials"][0]["summary_path"])
        path.write_bytes(self.original_summary + b" ")
        try:
            with pytest.raises(PermissionError,
                               match="terminal evidence does not bind protected summary"):
                f.execute(launch=True, without_launchers=True)
            assert not f.c.get(operation_id="op")["released"]
        finally:
            path.write_bytes(self.original_summary)

    @precondition(lambda self: self.phase == "TERMINAL_UNRELEASED")
    @rule()
    def recover_in_new_runtime(self):
        from server.runtime import Runtime
        f = self.fixture
        f.runtime.executor.shutdown()
        f.runtime = Runtime(output_root=f.out)
        f.addCleanup(f.runtime.executor.shutdown)
        result = f.execute(launch=True, without_launchers=True)
        assert result["status"] == "APPROVED_CASES_COMPLETED"
        self.phase = "SETTLED"

    @precondition(lambda self: self.phase == "SETTLED")
    @rule()
    def read_original_again(self):
        result = self.fixture.execute(launch=True, without_launchers=True)
        assert result["status"] == "APPROVED_CASES_COMPLETED"
        assert result["scientific_acceptance"] == "NOT_ESTABLISHED"

    @check_invariant()
    def original_effects(self):
        from pathlib import Path
        from server.native_solve_accounting import NS
        f = self.fixture
        row = f.c.get(operation_id="op")
        clock = f.clock.status()
        if self.phase == "READY":
            assert row is None
            assert not f.workers
            assert clock["verified_elapsed_ns"] == 0
            return
        assert row["job_id"] == self.original_job
        assert bool(row["released"]) == (self.phase == "SETTLED")
        assert clock["verified_elapsed_ns"] == 40 * NS
        assert clock["remaining_settled_ns"] == 14360 * NS
        assert not clock["pending_operations"]
        assert len(f.workers) == 1
        assert sorted(f.started_calls) == ["A05", "A07"]
        assert Path(f.project["cases"][0]["trials"][0]["summary_path"]).read_bytes() == self.original_summary


TestOriginalNativeSettlement = OriginalNativeSettlementMachine.TestCase
TestOriginalNativeSettlement.settings = settings(
    max_examples=8, stateful_step_count=8, deadline=None)


class OriginalPublicationProgressMachine(RuleBasedStateMachine):
    """Generated failures at the actual original-authorization entry.

    The oracle tracks physical copy loss independently of returned statuses.
    With a surviving original and the enrolled delegate available, progress
    must occur within lookup / delegate reconciliation / lookup, not HOLD.
    """
    def __init__(self):
        super().__init__()
        from test_ua_publication_progress import PublicationProgressHarness
        self.h = PublicationProgressHarness()
        try:
            self.h.issue()
        except BaseException:
            self.h.close()
            raise
        self.public = self.backup = True

    def reconcile(self):
        from unittest.mock import patch
        h = self.h
        with patch('server.ua_node_delegation.issue_delegated_packet', side_effect=AssertionError('no new grant')), \
             patch('server.ua_gateway_bootstrap._review_lane', side_effect=AssertionError('no retired role')):
            result = h.observe()
            if not self.public:
                assert self.backup
                assert result['status'] == 'AWAITING_DELEGATE'
                assert h.observe() == result
                h.run(result['reference'])  # lose reply, repeat same request
                assert h.run(result['reference'])['reference'] == h.ref
                self.public = self.backup = True
            assert h.observe()['reference'] == h.ref
            assert h.observe()['status'] == 'DELEGATED_ARTIFACT_PUBLISHED'
            h.verify()

    @precondition(lambda self: self.public and self.backup)
    @rule()
    def lose_publication(self):
        self.h.target.unlink()
        self.public = False

    @precondition(lambda self: self.public and self.backup)
    @rule()
    def lose_archive(self):
        self.h.archive.unlink()
        self.backup = False

    @rule()
    def recover_original(self):
        self.reconcile()

    @rule()
    def restart_enrolled_delegate(self):
        identity = self.h.f.identity
        self.h.f.identity = dict(identity, pid=identity['pid']+1, birth_ns=identity['birth_ns']+1)
        self.reconcile()

    @rule()
    def reject_changed_scope(self):
        from server.ua_node_delegation import advance_project_publication
        from test_ua_node_delegation import ADMIN
        h = self.h; f = h.f
        with pytest.raises(PermissionError):
            advance_project_publication(h.service,h.config,ADMIN,purpose='UA_PROJECT_GRANT',
                index_sha256='f'*64,original_only=True,protect=f.protect,now_ns=lambda:f.now)

    @check_invariant()
    def original_unchanged(self):
        h = self.h
        assert self.public or self.backup
        assert h.target.exists() == self.public
        assert h.archive.exists() == self.backup
        for path in (h.target,h.archive):
            if path.exists():
                assert path.read_bytes() == h.original
        assert h.ledger.read_bytes() == h.ledger_bytes
        assert not list(h.reviews.iterdir())

    def teardown(self):
        try:
            # A positive witness is mandatory even for traces consisting only
            # of faults or denied attempts. No dependence on random rule choice.
            self.reconcile()
        finally:
            self.h.close()


TestOriginalPublicationProgress = OriginalPublicationProgressMachine.TestCase
TestOriginalPublicationProgress.settings = settings(max_examples=15,stateful_step_count=12,deadline=None)


class SiteLocatorProgressMachine(RuleBasedStateMachine):
    """Actual locator persistence under repeated registration and restart.

    Registry/ACL/token are controlled OS boundaries. Manifest production and
    native execution are separately exercised by the production composition.
    """
    def __init__(self):
        super().__init__()
        from contextlib import ExitStack
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from test_ua_site_locator import controlled_registry
        self.stack=ExitStack()
        self.root=Path(self.stack.enter_context(TemporaryDirectory())).resolve()
        self.manifests=self.root/'manifests'; self.manifests.mkdir()
        self.other=self.root/'other'; self.other.mkdir()
        self.registry=controlled_registry(self.stack)
        self.registered=False

    def register(self,root):
        from pathlib import Path
        from server.ua_site_locator import register_site_locator
        return register_site_locator(root,protect=lambda p,s:Path(p))

    @rule()
    def register_or_replay(self):
        self.register(self.manifests)
        self.registered=True

    @precondition(lambda self:self.registered)
    @rule()
    def reject_conflicting_registration(self):
        with pytest.raises(PermissionError): self.register(self.other)

    @rule()
    def restart_and_read(self):
        from server.ua_site_locator import read_site_locator
        observed=read_site_locator()
        if self.registered:
            assert observed['manifest_root']==str(self.manifests)
        else:
            assert observed is None

    @check_invariant()
    def no_duplicate_or_overwrite(self):
        assert self.registry.writes==int(self.registered)

    def teardown(self):
        try:
            self.register_or_replay()
            self.restart_and_read()
            self.no_duplicate_or_overwrite()
        finally:
            self.stack.close()


TestSiteLocatorProgress=SiteLocatorProgressMachine.TestCase
TestSiteLocatorProgress.settings=settings(max_examples=15,stateful_step_count=12,deadline=None)
