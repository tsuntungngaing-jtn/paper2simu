"""Actual case controller + calibration ledger regression; no native calls."""
from tempfile import TemporaryDirectory
from unittest import TestCase

from server.orchestrator import ClosedLoopController
from server.calibration import CalibrationLedger
from server.scientific_validity import evaluate_scientific_validity


def candidate(v=1.0):
    return {"quantity_id":"velocity","value":v,"unit":"m/s","origin":"assumption",
            "range":[.5,2.0],"basis":"bounded hypothesis","constraints":["positive"],
            "evidence_refs":["candidate derivation"],"falsifier":"mass imbalance",
            "calibration_refs":[],"validation_refs":[]}


def spec():
    return {"current_task":"solve",
            "exploration_policy":{"mode":"UNATTENDED_CONDITIONAL","authorization_ref":"original test scope","max_candidates":2},
            "missing_information":[{"quantity_id":"velocity","description":"missing velocity","kind":"paper_parameter",
                                    "unit":"m/s","affects":["solve","claim_validation"]}],
            "acceptance_spec":{"criteria":[{"id":"T","metric":"relative_error","reference":100,"tolerance":.15,"unit":"K"}]}}


class Exploration(TestCase):
    def test_at04_and_at06_candidate_is_not_final_pass(self):
        with TemporaryDirectory() as d:
            c=ClosedLoopController(d)
            self.assertEqual(c.start("p",spec())["workflow_state"],"EVIDENCE_INTAKE")
            self.assertFalse(c.pending_decisions("p")[0]["requires_user"])
            self.assertFalse(c.admit("p","solve")["success"])
            a=c.propose_exploration("p",[candidate()])
            self.assertEqual(c.select_exploration("p",a["candidate_id"])["dependency_admission"]["status"],"CONDITIONAL_READY")
            self.assertFalse(c.admit("p","claim_validation")["success"])
            c=ClosedLoopController(d)
            self.assertEqual(c.admit("p","solve")["candidate_id"],a["candidate_id"])
            self.assertFalse(c.state("p")["spec"]["missing_information"][0].get("resolved",False))
            c.record_execution("p","r","COMPLETED")
            s=c.state("p")
            result=c.evaluate_acceptance("p","r",s["model_revision"],s["spec_revision"],{"T":{"value":100,"unit":"K"}})
            self.assertEqual(result["numeric_comparison_status"],"PASS")
            self.assertEqual(result["status"],"CONDITIONAL")
            result=c.evaluate_acceptance("p","r",s["model_revision"],s["spec_revision"],{"T":{"value":115,"unit":"K"}})
            self.assertEqual(result["status"],"FAIL")
            with self.assertRaisesRegex(ValueError,"resume"):
                c.start("p",spec())

    def test_candidates_do_not_override_real_dependency_or_reset_limit(self):
        with TemporaryDirectory() as d:
            s=spec()
            s["missing_information"].append({"description":"actual resource permission","affects":["solve"]})
            c=ClosedLoopController(d)
            self.assertEqual(c.start("p",s)["workflow_state"],"WAITING_FOR_USER")
            a=c.propose_exploration("p",[candidate()])
            self.assertFalse(c.select_exploration("p",a["candidate_id"])["dependency_admission"]["success"])
            bad=candidate()
            bad.update(origin="fitted",calibration_refs=["same"],validation_refs=["same"])
            with self.assertRaisesRegex(ValueError,"independent"):
                c.propose_exploration("p",[bad])
            b=c.propose_exploration("p",[candidate(1.2)])
            self.assertNotEqual(a["candidate_id"],b["candidate_id"])
            with self.assertRaisesRegex(ValueError,"budget"):
                c.propose_exploration("p",[candidate(1.4)])

    def test_ua_ai_only_conflict_creates_conditional_candidate_not_human_wait(self):
        with TemporaryDirectory() as d:
            s = spec()
            s.update(ua_contract="UA-20261208", interaction_mode="AI_ONLY",
                     execution_profile="STRICT_MULTI_AGENT", review_requirement="INDEPENDENT_REQUIRED")
            s["missing_information"][0].update(requires_user=True,
                evidence_status="CONFLICTING", conflict_refs=["paper table", "paper figure"])
            controller = ClosedLoopController(d)
            self.assertEqual(controller.start("p", s)["workflow_state"], "EVIDENCE_INTAKE")
            self.assertFalse(controller.pending_decisions("p")[0]["requires_user"])
            with self.assertRaisesRegex(ValueError, "conflicting source"):
                controller.propose_exploration("p", [candidate()])
            a = candidate()
            a["evidence_refs"] = ["paper table", "paper figure", "physical estimate"]
            proposal = controller.propose_exploration("p", [a])
            self.assertEqual(controller.select_exploration("p", proposal["candidate_id"])
                             ["dependency_admission"]["status"], "CONDITIONAL_READY")
            self.assertFalse(controller.admit("p", "solve")["native_execution_authorized"])
            self.assertFalse(controller.admit("p", "claim_validation")["success"])
            self.assertEqual(controller.state("p")["initial_spec"], s)

    def test_ua_human_participation_and_actual_authority_not_guessed(self):
        for mode, external in (("HUMAN_PARTICIPATES", False), ("AI_ONLY", True)):
            with self.subTest(mode=mode), TemporaryDirectory() as d:
                s = spec()
                s.update(ua_contract="UA-20261208", interaction_mode=mode,
                         execution_profile="STRICT_MULTI_AGENT", review_requirement="INDEPENDENT_REQUIRED")
                if external:
                    s["missing_information"].append({"description":"resource authority", "affects":["solve"]})
                controller = ClosedLoopController(d)
                self.assertEqual(controller.start("p", s)["workflow_state"], "WAITING_FOR_USER")
                self.assertFalse(controller.admit("p", "solve")["success"])
                if external:
                    a = controller.propose_exploration("p", [candidate()])
                    self.assertFalse(controller.select_exploration("p", a["candidate_id"])
                                     ["dependency_admission"]["success"])
                else:
                    with self.assertRaises(ValueError):
                        controller.propose_exploration("p", [candidate()])

    def test_ua_categorical_native_setting_candidates(self):
        # Synthetic choices only: no vendor capability or production authority.
        for kind, task, alternatives in (
            ("paper_mesh", "mesh", ["structured", "unstructured"]),
            ("paper_solver_setting", "solver_configuration", ["direct", "iterative"]),
            ("paper_postprocessing_setting", "postprocessing", ["area_average", "mass_average"]),
            ("paper_model_choice", "physics_binding", ["model_a", "model_b"]),
        ):
            with self.subTest(kind=kind), TemporaryDirectory() as d:
                s = spec()
                s.update(ua_contract="UA-20261208", interaction_mode="AI_ONLY",
                         execution_profile="STRICT_MULTI_AGENT", review_requirement="INDEPENDENT_REQUIRED",
                         current_task=task)
                s["missing_information"][0].update(kind=kind, quantity_id="method",
                    description="synthetic unknown method", unit="1", affects=[task, "claim_validation"])
                c = ClosedLoopController(d)
                self.assertEqual(c.start("p", s)["workflow_state"], "EVIDENCE_INTAKE")
                self.assertFalse(c.admit("p", task)["success"])
                a = dict(candidate(), quantity_id="method", unit="1", value=alternatives[0],
                         range=alternatives, basis="synthetic alternative method",
                         constraints=["requires physical and native compatibility"],
                         falsifier="fails conservation or convergence check")
                for bad in ([alternatives[0]], [alternatives[0], alternatives[0]]):
                    with self.assertRaisesRegex(ValueError, "distinct categorical"):
                        c.propose_exploration("p", [dict(a, range=bad)])
                with self.assertRaisesRegex(ValueError, "categorical alternatives"):
                    c.propose_exploration("p", [dict(a, value="unlisted")])
                p = c.propose_exploration("p", [a])
                c.select_exploration("p", p["candidate_id"])
                readback = ClosedLoopController(d).admit("p", task)
                self.assertEqual(readback["status"], "CONDITIONAL_READY")
                self.assertFalse(readback["native_execution_authorized"])
                self.assertFalse(c.admit("p", "claim_validation")["success"])
                other = c.propose_exploration("p", [dict(a, value=alternatives[1])])
                self.assertNotEqual(p["candidate_id"], other["candidate_id"])

    def test_ua_numeric_parameter_cannot_be_replaced_by_category(self):
        with TemporaryDirectory() as d:
            s = spec()
            s.update(ua_contract="UA-20261208", interaction_mode="AI_ONLY",
                     execution_profile="STRICT_MULTI_AGENT", review_requirement="INDEPENDENT_REQUIRED")
            c = ClosedLoopController(d)
            c.start("p", s)
            with self.assertRaisesRegex(ValueError, "categorical alternatives"):
                c.propose_exploration("p", [dict(candidate(), value="slow", range=["slow", "fast"])])

    def test_ua_user_decision_requires_trusted_host_and_preserves_authority(self):
        from server.review_authority import ReviewAuthority
        for mode in ("AI_ONLY", "HUMAN_PARTICIPATES"):
            with self.subTest(mode=mode), TemporaryDirectory() as d:
                s = spec()
                s.update(ua_contract="UA-20261208", interaction_mode=mode,
                         execution_profile="STRICT_MULTI_AGENT", review_requirement="INDEPENDENT_REQUIRED")
                s["missing_information"].append({"description":"actual resource permission","affects":["solve"]})
                controller = ClosedLoopController(d)
                controller.start("p", s)
                decisions = controller.pending_decisions("p")
                scientific, external = [x["decision_id"] for x in decisions]
                payload = dict(value=1.0,unit="m/s",user_evidence_ref="synthetic-user-receipt")
                with self.assertRaises(PermissionError):
                    controller.resolve_decision("p",scientific,"supply_value",**payload)
                self.assertEqual(controller.evidence("p"),[])
                observed = []
                def verify(kind, record):
                    observed.append((kind,record))
                    return (kind=="ua_user_scientific_decision" and record["case_id"]=="p"
                            and record["decision_id"]==scientific
                            and record["payload"].get("user_evidence_ref")=="synthetic-user-receipt")
                # Controlled host callback; no real user authentication claim.
                controller = ClosedLoopController(d,user_decision_authority=ReviewAuthority("a"*64,"b"*64,verify))
                with self.assertRaises(PermissionError):
                    controller.resolve_decision("p",external,"supply_value",**payload)
                if mode=="AI_ONLY":
                    with self.assertRaises(PermissionError):
                        controller.resolve_decision("p",scientific,"supply_value",**payload)
                    self.assertEqual(observed,[])
                else:
                    with self.assertRaisesRegex(ValueError,"verification rejected"):
                        controller.resolve_decision("p",scientific,"supply_value",
                                                    **dict(payload,user_evidence_ref="unknown-receipt"))
                    record=controller.resolve_decision("p",scientific,"supply_value",**payload)
                    self.assertEqual(record["source_document"],"synthetic-user-receipt")
                    self.assertEqual(record["decision"],"user_approved")
                    self.assertFalse(controller.admit("p","solve")["success"])
                    self.assertEqual(controller.state("p")["initial_spec"],s)

    def test_original_profile_unchanged(self):
        with TemporaryDirectory() as d:
            s=spec()
            del s["exploration_policy"]
            self.assertEqual(ClosedLoopController(d).start("p",s)["workflow_state"],"WAITING_FOR_USER")


class Calibration(TestCase):
    def test_generic_gate_consumes_same_ledger(self):
        l=CalibrationLedger()
        rec=l.fit(parameter_id="k",value=1,unit="1",target_claim_id="fit",method="test",
                  run_id="r",data_ids=["fit-data"],model_revision=1,spec_revision=1)
        def evaluate(run):
            return evaluate_scientific_validity(execution_status="PASS",numerical_status="PASS",
                required_checks_status="PASS",parameter_beliefs=[rec],calibration_ledger=l,
                model_revision=1,spec_revision=1,holdout_run_id=run)["scientific_status"]
        self.assertEqual(evaluate("r"),"CALIBRATED_NOT_INDEPENDENTLY_VALIDATED")
        self.assertEqual(l.final_status("k"),"CALIBRATED_NOT_INDEPENDENTLY_VALIDATED")
        for run,data in (("same-data","fit-data"),("independent","other-data")):
            l.record_holdout(parameter_id="k",claim_id=run,partition={"data_ids":[data]},
                frozen_parameter_ids=["k"],frozen_model_revision=1,holdout_run_id=run,
                score={"q":{"status":"PASS"}},evidence_paths=["fixture-evidence"])
        self.assertEqual(evaluate("same-data"),"CALIBRATED_NOT_INDEPENDENTLY_VALIDATED")
        self.assertEqual(evaluate("independent"),"PASS")
        self.assertEqual(evaluate("different"),"CALIBRATED_NOT_INDEPENDENTLY_VALIDATED")
        self.assertEqual(evaluate_scientific_validity(execution_status="PASS",numerical_status="PASS",
                required_checks_status="PASS",parameter_beliefs=[rec])["scientific_status"],
                "CALIBRATED_NOT_INDEPENDENTLY_VALIDATED")

    def test_controller_persists_calibration_and_rejects_fit_only(self):
        with TemporaryDirectory() as d:
            s=spec()
            s.pop("exploration_policy")
            s.pop("missing_information")
            c=ClosedLoopController(d)
            c.start("p",s)
            c.record_execution("p","fit-run","COMPLETED")
            c.record_calibration_fit("p",parameter_id="k",value=1,unit="1",target_claim_id="fit",
                                     method="test",run_id="fit-run",data_ids=["a"])
            c=ClosedLoopController(d)
            self.assertEqual(c.evaluate_acceptance("p","fit-run",1,1,{"T":{"value":100,"unit":"K"}})["status"],
                             "CALIBRATED_NOT_INDEPENDENTLY_VALIDATED")
            c.record_execution("p","holdout-run","COMPLETED")
            c.record_calibration_holdout("p",parameter_id="k",claim_id="validation",
                partition={"data_ids":["b"]},holdout_run_id="holdout-run",
                score={"T":{"status":"PASS"}},evidence_paths=["fixture-evidence"])
            self.assertEqual(c.evaluate_acceptance("p","holdout-run",1,1,{"T":{"value":100,"unit":"K"}})["status"],"PASS")


class OriginalResume(TestCase):
    def test_exact_resume_and_contract_conflict(self):
        with TemporaryDirectory() as d:
            c=ClosedLoopController(d)
            s=spec()
            c.start("p",s)
            c.record_execution("p","r","FAIL")
            reopened=ClosedLoopController(d)
            self.assertEqual(reopened.resume("p",s)["budgets"]["solve_count"],1)
            altered=spec()
            altered["acceptance_spec"]["criteria"][0]["tolerance"]=.2
            with self.assertRaisesRegex(ValueError,"contract differs"):
                reopened.resume("p",altered)
            self.assertEqual(reopened.state("p")["budgets"]["solve_count"],1)
