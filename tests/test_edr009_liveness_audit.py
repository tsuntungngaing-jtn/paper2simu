"""EDR-009 audit witnesses, not acceptance tests or production authority.

Only boundary observations/ACL and vendor Worker are controlled. The registered
policy, current resource guard, original SQLite Coordinator and runner are real.
Known blocked witnesses are asserted explicitly; a passing witness is NOT
evidence that unattended execution is accepted.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import partial
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from server import pc10_native_entry as entry, pc10_native_policy as policy
from server import pc10_enrollment as enrollment, current_resource_admission as admission
from server.coordination import Coordinator, ResourceBusy, initialize


@contextmanager
def fixture_context(cls):
    fixture = cls()
    fixture.setUp()
    try:
        yield fixture
    finally:
        fixture.doCleanups()


def registered_fixture(f, *, complete):
    f.p.update(submission_window_expires_ns=None,
               authorization_expires_ns=time.time_ns()+10**12)
    for i, op in enumerate([*f.p["fixtures"], f.p["production"]]):
        model=f.out/("model-%d.mph" % i)
        model.write_bytes(("controlled input %d" % i).encode())
        op["preparation"].update(model_path=str(model), mph_sha256=policy.sha_file(model),
            result_path=str(f.out/("result-%d.mph" % i)), progress_path=str(f.out/("progress-%d.log" % i)))
        op["cap_seconds"]=8
    scope=dict(schema="current-resource-admission/task/1", resource_id="original",
               host=f.record["host"], roots=f.record["roots"],
               authorization_expires_ns=f.p["authorization_expires_ns"])
    if complete:
        ev=f.record["observations"]
        scope.update(epoch_id="isolated-test", license_type="CPU_LOCKED",
            license_evidence=ev, coverage_evidence=ev, records=[],
            excluded_entries=[dict(entry_id="legacy",kind="WINDOWS_SERVICE",name="Legacy",
                command_fragments=["legacy.py"],evidence=ev)])
    f.record["current_admission"]=scope
    f.request.write_text(json.dumps(f.p))
    f.receipt.write_text(json.dumps(f.record))
    ready=enrollment.prepare_registration(f.request,f.receipt)
    assert ready["status"]=="REGISTRATION_DRAFT_READY", ready["blockers"]
    prepared=f.root/"prepared.json"
    prepared.write_text(json.dumps(ready["draft"]))
    target=f.root/"registered.json"
    assert policy.register_policy(prepared,target)["status"]=="LOCAL_POLICY_REGISTERED"
    return policy.LocalPolicy(target)


def identity():
    return {"sid":"test-sid","pid":100,"birth_ns":1}


def test_edr009_registration_success_is_not_admission_success():
    from test_pc10_enrollment import Preparation
    with fixture_context(Preparation) as f, \
         patch.object(policy,"windows_admin",return_value=identity()), \
         patch.object(policy,"source_digest",return_value="b"*64), \
         patch.dict(os.environ,{"PAPER2SIMU_REQUIRE_A04_GATE":"0"}):
        loaded=registered_fixture(f,complete=False)
        assert loaded.check_submission([])==0
        with pytest.raises(PermissionError,match="current scope differs"):
            admission.current_records(loaded,loaded.roots,loaded.data["fixtures"][0]["operation_id"],
                                      observer=lambda:pytest.fail("invalid scope reached OS observer"))
        assert not Path(loaded.data["coordination_db"]).exists()
        print("EDR009_F03: REGISTERED -> RESOURCE_SCOPE_REJECTED; no native launch")


def test_edr009_complete_registration_actual_guard_runner_repeats_phase_hold():
    from test_pc10_enrollment import Preparation
    from test_pc10_native_entry import ControlledWorker
    from server import pc10_research
    live={"boot":datetime.fromtimestamp(1000,timezone.utc).isoformat(),
          "processes":[{"ProcessId":999999,"Name":"System"}],
          "services":[{"Name":"Legacy","State":"Stopped","StartMode":"Disabled"}],"tasks":[]}
    actual_current=admission.current_records
    actual_run=entry.run_one
    with fixture_context(Preparation) as f, \
         patch.object(policy,"windows_admin",return_value=identity()), \
         patch.object(policy,"source_digest",return_value="b"*64), \
         patch.object(entry,"protected",side_effect=lambda p,sid:Path(p)), \
         patch.object(admission,"protected",side_effect=lambda p,sid:Path(p)), \
         patch.object(pc10_research,"protected",side_effect=lambda p,sid:Path(p)), \
         patch.object(admission,"current_records",side_effect=partial(actual_current,observer=lambda:live)), \
         patch.object(entry,"run_one",side_effect=partial(actual_run,worker_factory=ControlledWorker)), \
         patch.dict(os.environ,{"PAPER2SIMU_REQUIRE_A04_GATE":"0"}):
        ControlledWorker.created=[]
        loaded=registered_fixture(f,complete=True)
        initial=loaded.path.read_bytes()
        first=entry.run(loaded)
        assert first["status"]=="PHASE_CONTRACT_UNVERIFIED", first
        assert all(x["status"]=="OBSERVATION_COMPLETE" and x["resource_released"] for x in first["fixtures"])
        c,_=entry.open_domain(loaded)
        assert len(c.inspect())==2 and all(x["released"] for x in c.inspect())
        for _ in range(3):
            assert entry.run(policy.LocalPolicy(loaded.path))==first
        assert len(ControlledWorker.created)==2
        assert loaded.path.read_bytes()==initial
        assert not Path(loaded.data["production_clock"]).exists()
        assert not (loaded.audit/"attached-phase-review.json").exists()
        print("EDR009_F04: REGISTERED -> TWO FIXTURES RELEASED -> PHASE_CONTRACT_UNVERIFIED x4; zero production submissions")


def test_edr009_actual_coordinator_interleaving_hypothesis():
    pytest.importorskip("hypothesis")
    from hypothesis import settings
    from hypothesis.stateful import RuleBasedStateMachine, rule, precondition, invariant, run_state_machine_as_test

    class ClaimMachine(RuleBasedStateMachine):
        def __init__(self):
            super().__init__()
            self.tmp=tempfile.TemporaryDirectory()
            root=Path(self.tmp.name).resolve()
            self.out=root/"out"
            self.out.mkdir()
            db=root/"coord.sqlite"
            initialize(db,"test-resource",roots=[self.out])
            self.c=Coordinator(db,"test-resource")
            self.p=SimpleNamespace(sid="test-sid",recheck=lambda:None,check_submission_window=lambda:None)
            self.expected={"pid":4321,"birth_ns":123,"sid":"test-sid"}
            self.phase="idle"
            self.row=None
            self.i=0

        def teardown(self):
            self.tmp.cleanup()

        @precondition(lambda self:self.phase=="idle")
        @rule()
        def reserve(self):
            self.i+=1
            self.row=self.c.reserve("op-"+str(self.i),{"scope":{"resource_id":"test-resource",
                "expires_ns":time.time_ns()+10**12}},"owner","native_fixture")
            self.phase="reserved"

        @precondition(lambda self:self.phase=="reserved")
        @rule()
        def launching(self):
            self.c.transition(self.row["job_id"],"owner","launching")
            self.phase="launching"

        @precondition(lambda self:self.phase=="launching")
        @rule()
        def running(self):
            self.c.transition(self.row["job_id"],"owner","running",details={"worker":self.expected})
            self.phase="running"

        @precondition(lambda self:self.phase=="running")
        @rule()
        def stopping(self):
            self.c.transition(self.row["job_id"],"owner","stopping")
            self.phase="stopping"

        @precondition(lambda self:self.phase in {"reserved","running","stopping"})
        @rule()
        def settle(self):
            proof={"never_started":True} if self.phase=="reserved" else {"native_stopped":True,"evidence":{"controlled":True}}
            self.c.release(self.row["job_id"],"owner",proof)
            self.phase="idle"

        @rule()
        def probe(self):
            with patch.object(entry,"_observe_busy_worker",return_value=self.expected), \
                 patch.object(entry.time,"sleep",return_value=None):
                if self.phase=="idle":
                    assert entry.wait_for_known_claim(self.p,self.c) is None
                elif self.phase=="running":
                    assert entry.wait_for_known_claim(self.p,self.c)==self.row["job_id"]
                else:
                    # Even an original healthy reserved/launching transition
                    # currently has no automatic wait path. Stopping with a
                    # default details=None transition loses worker identity.
                    with pytest.raises(PermissionError,match="no verified live local owner"):
                        entry.wait_for_known_claim(self.p,self.c)

        @invariant()
        def retain_claim(self):
            active=[x for x in self.c.inspect() if not x["released"]]
            assert len(active)==(0 if self.phase=="idle" else 1)
            if active:
                assert active[0]["job_id"]==self.row["job_id"]
                with pytest.raises(ResourceBusy):
                    self.c.reserve("challenger",{},"challenger","native_fixture")

    run_state_machine_as_test(ClaimMachine,settings=settings(max_examples=30,stateful_step_count=15,deadline=None))
    print("EDR009_F05: real Coordinator stateful probes; reserved/launching/default stopping are hold witnesses, not automatic wait")


@pytest.mark.parametrize("automatic", [False,True])
def test_edr009_tlc_useful_completion_not_departure(automatic):
    jar=Path(os.environ.get("RUNNER_TEMP","/nonexistent"))/"tla2tools.jar"
    if not jar.is_file():
        pytest.skip("TLC jar installed only in verification workflow")
    with tempfile.TemporaryDirectory() as td:
        root=Path(td)
        (root/"EDR009Audit.tla").write_text(r'''---- MODULE EDR009Audit ----
EXTENDS TLC
CONSTANT AUTO_REVIEW
VARIABLE phase

Init == phase = "REGISTERED"
Fixture == /\ phase = "REGISTERED"
           /\ phase' = "FIXTURE_COMPLETE"
Review == /\ AUTO_REVIEW
          /\ phase = "FIXTURE_COMPLETE"
          /\ phase' = "REVIEWED"
Solve == /\ phase = "REVIEWED"
         /\ phase' = "DONE"
Next == Fixture \/ Review \/ Solve
Spec == Init /\ [][Next]_phase
             /\ WF_phase(Fixture)
             /\ WF_phase(Review)
             /\ WF_phase(Solve)
Completion == <> (phase = "DONE")
====
''',encoding="utf-8")
        (root/"EDR009Audit.cfg").write_text("SPECIFICATION Spec\nCONSTANT AUTO_REVIEW = "+("TRUE" if automatic else "FALSE")+"\nPROPERTY Completion\n",encoding="utf-8")
        result=subprocess.run(["java","-cp",str(jar),"tlc2.TLC","-workers","1","-deadlock",
            "-metadir",str(root/"states"),"-config","EDR009Audit.cfg","EDR009Audit.tla"],cwd=root,
            capture_output=True,text=True,timeout=120)
    output=result.stdout+result.stderr
    if automatic:
        assert result.returncode==0 and "No error has been found" in output,output
    else:
        assert result.returncode!=0 and "temporal" in output.lower() and "violat" in output.lower(),output
        assert "FIXTURE_COMPLETE" in output,output
    print("EDR009_TLC", "AUTO_REVIEW_ASSUMPTION_PASS" if automatic else "CURRENT_MISSING_PRODUCER_COUNTEREXAMPLE")


def _mutate_function(fn, anchor, replacement):
    """Compile one explicit source mutant in isolated function globals."""
    import inspect
    import textwrap
    src=textwrap.dedent(inspect.getsource(fn))
    assert src.count(anchor)==1, "mutation anchor missing or ambiguous"
    local={}
    # Definition is isolated in locals; the function reads the original
    # module globals so the existing controlled boundary patches still work.
    exec(compile(src.replace(anchor,replacement,1),"<edr009-test-mutant>","exec"),fn.__globals__,local)
    return local[fn.__name__]


def test_edr009_mutant_reject_verified_busy_claim_is_killed():
    from test_pc10_native_entry import EntryIntegration
    # First establish the unmutated positive oracle.
    with fixture_context(EntryIntegration) as f:
        f.test_busy_owned_claim_releases_then_original_fixture_runs()
    mutant=_mutate_function(entry.wait_for_known_claim,
        'time.sleep(.2)\n    return row["job_id"]',
        'raise PermissionError("mutant rejects verified live claim")')
    with fixture_context(EntryIntegration) as f, patch.object(entry,"wait_for_known_claim",mutant):
        with pytest.raises(PermissionError,match="mutant rejects verified live claim"):
            f.test_busy_owned_claim_releases_then_original_fixture_runs()


def test_edr009_mutant_restore_common_deadline_is_killed():
    from test_pc10_native_entry import EntryIntegration
    with fixture_context(EntryIntegration) as f:
        f.test_queue_distinct_explicit_task_lifetimes()
    mutant=_mutate_function(entry.run_queue,'if not lifetime_queue:','if True:')
    with fixture_context(EntryIntegration) as f, patch.object(entry,"run_queue",mutant):
        with pytest.raises(PermissionError,match="queue effective management windows differ"):
            f.test_queue_distinct_explicit_task_lifetimes()


def test_edr009_mutant_restore_duplicate_window_is_killed():
    from test_pc10_registered_window import RegisteredWindow
    with fixture_context(RegisteredWindow) as f:
        f.test_explicit_task_lifetime_no_second_window_or_renewal()
    mutant=_mutate_function(policy.LocalPolicy.check_submission_window,
        'expiry is None or time.time_ns() < expiry',
        'expiry is not None and time.time_ns() < expiry')
    with fixture_context(RegisteredWindow) as f, patch.object(policy.LocalPolicy,"check_submission_window",mutant):
        with pytest.raises(PermissionError,match="SUBMISSION_WINDOW_EXPIRED"):
            f.test_explicit_task_lifetime_no_second_window_or_renewal()


def test_edr009_mutant_ignore_expired_window_is_killed():
    from test_pc10_registered_window import RegisteredWindow
    with fixture_context(RegisteredWindow) as f:
        f.test_expired_blocks_then_actual_attachment_allows_submission()
    mutant=_mutate_function(policy.LocalPolicy.check_submission_window,
        'expiry is None or time.time_ns() < expiry','True')
    with fixture_context(RegisteredWindow) as f, patch.object(policy.LocalPolicy,"check_submission_window",mutant):
        with pytest.raises(AssertionError,match="PermissionError not raised"):
            f.test_expired_blocks_then_actual_attachment_allows_submission()
