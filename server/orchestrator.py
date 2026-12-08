"""Thin closed-loop controller over existing MCP/contracts. No extra agents."""
from __future__ import annotations

from typing import Any
import math
import copy

from .contracts import aggregate
from .decisions import DecisionGate
from .evidence import EvidenceLedger
from .workflow_state import WorkflowStore
from . import autonomous_exploration as exploration
from .calibration import CalibrationLedger
from .scientific_validity import evaluate_scientific_validity

from .acceptance_contract import LAYER_ORDER, validate_acceptance
from .review_authority import ReviewAuthority, content_digest, require_verified


class ClosedLoopController:
    def __init__(self, root, budgets: dict | None = None, *, user_decision_authority=None):
        self._user_decision_authority = user_decision_authority
        extra = {}
        if budgets:
            extra.update(budgets)
        self.store = WorkflowStore(root)
        self._evidence: dict[str, EvidenceLedger] = {}
        self._specs: dict[str, dict] = {}
        self._gate = DecisionGate()
        self._default_budgets = extra
        self._hydrate()

    def _hydrate(self):
        for case_id, case in self.store._cases.items():
            self._specs[case_id] = copy.deepcopy(case.get('spec') or {})
            self._evidence[case_id] = EvidenceLedger.from_records(case.get('evidence_records') or [])

    def _flush_evidence(self, case_id: str):
        case = self.store.get(case_id)
        case['evidence_records'] = self._evidence[case_id].all()
        case['spec'] = self._specs.get(case_id, case.get('spec') or {})
        self.store.save(case)

    def start(self, case_id: str, spec: dict | None = None) -> dict:
        extra = dict(self._default_budgets)
        spec = copy.deepcopy(spec or {})
        self._validate_acceptance(spec.get('acceptance_spec'))
        explore = exploration.enabled(spec)
        if case_id in self.store._cases:
            raise ValueError("original case exists; resume without resetting budgets")
        # Compile the entire initial scientific snapshot before creating
        # the durable case. A crash cannot leave an empty case ID that later
        # rejects its own original contract or tempts a budget reset.
        evidence = EvidenceLedger()
        missing = spec.get('missing_information') or []
        decisions = []
        for item in missing:
            if item.get('resolved'):
                continue
            req = self._gate.evaluate_missing(
                quantity_id=item.get('quantity_id') or item['description'],
                description=item['description'], affects=item.get('affects') or [],
                current_task=(item.get('affects') or ['solve'])[0], candidates=item.get('candidates') or [],
                sensitivity='unknown')
            if req:
                if explore and exploration.scientific_gap(item, spec):
                    req.update(requires_user=False, status='exploration_pending',
                               consequence_if_unresolved='Only dependent candidate/claim blocked',
                               next_action='A01/A02/A03/A09 propose bounded evidence-labeled candidates')
                decisions.append(req)
        extra.update(pending_decisions=decisions,spec=spec,initial_spec=copy.deepcopy(spec),
                     evidence_records=evidence.all())
        case = self.store.create(case_id, **extra)
        self._specs[case_id] = spec
        self._evidence[case_id] = evidence
        if not self.admit(case_id, spec.get('current_task', 'solve'))['success']:
            if not explore or any(d['requires_user'] for d in decisions
                                  if spec.get('current_task', 'solve') in d['affected_tasks']):
                return self.store.transition(case_id, 'WAITING_FOR_USER')
            return self.store.transition(case_id, 'EVIDENCE_INTAKE')
        return self.store.transition(case_id, 'EVIDENCE_INTAKE')

    def resume(self, case_id: str, spec: dict) -> dict:
        """Resume exactly the original contract; do not reinitialize the case."""
        case = self.store.get(case_id)
        original = case.get('initial_spec', case.get('spec'))
        if original != spec:
            raise ValueError('Original case contract differs; no replacement or budget reset')
        return case

    def state(self, case_id: str) -> dict:
        return self.store.get(case_id)

    def evidence(self, case_id: str) -> list[dict]:
        return self._evidence[case_id].all()

    def pending_decisions(self, case_id: str) -> list[dict]:
        return list(self.store.get(case_id).get('pending_decisions') or [])

    def admit(self, case_id: str, task: str) -> dict:
        spec = self._specs.get(case_id) or self.store.get(case_id).get('spec') or {}
        if exploration.enabled(spec):
            case = self.store.get(case_id)
            candidate = next((x for x in case.get('exploration_candidates', [])
                              if x['candidate_id'] == case.get('active_exploration_candidate')), None)
            return exploration.admission(spec, task, candidate)
        missing = spec.get('missing_information') or []
        blockers = [{'task': task, 'reason': m['description']}
                    for m in missing if not m.get('resolved') and task in (m.get('affects') or [])]
        allowed = not blockers
        return {'success': allowed, 'status': 'PASS' if allowed else 'BLOCKED',
                'task': task, 'blockers': blockers}

    def propose_exploration(self, case_id: str, assignments: list[dict]) -> dict:
        case = self.store.get(case_id)
        spec = self._specs[case_id]
        proposal = exploration.validate_candidate(spec, copy.deepcopy(assignments))
        candidates = list(case.get('exploration_candidates', []))
        prior = next((x for x in candidates if x['candidate_id'] == proposal['candidate_id']), None)
        if prior is not None:
            return {**prior, 'existing': True}
        if case['workflow_state'] in ('BUDGET_EXHAUSTED', 'PASS'):
            raise ValueError("original case is terminal")
        if len(candidates) >= spec['exploration_policy']['max_candidates']:
            raise ValueError("original candidate budget exhausted")
        candidates.append(proposal)
        case['exploration_candidates'] = candidates
        self.store.save(case)
        return proposal

    def select_exploration(self, case_id: str, candidate_id: str) -> dict:
        case = self.store.get(case_id)
        if case['workflow_state'] in ('SOLVING', 'BUDGET_EXHAUSTED', 'PASS'):
            raise ValueError("reconcile active solve or original terminal case before changing candidate")
        candidate = next((x for x in case.get('exploration_candidates', [])
                          if x['candidate_id'] == candidate_id), None)
        if candidate is None:
            raise ValueError("unknown original candidate")
        exploration.validate_candidate(self._specs[case_id], candidate['assignments'])
        if case.get('active_exploration_candidate') != candidate_id:
            case['active_exploration_candidate'] = candidate_id
            case['spec_revision'] += 1
            case['evidence_revision'] += 1
            case['requires_revalidation'] = True
            case.pop('acceptance_result', None)
            case['accepted_assumptions'] = list(case.get('accepted_assumptions') or []) + [{
                'candidate_id': candidate_id, 'spec_revision': case['spec_revision'],
                'assignments': copy.deepcopy(candidate['assignments']), 'certainty': 'conditional',
                'decision': 'autonomous_candidate_not_user_confirmed'}]
            self.store.save(case)
        return {**candidate, 'spec_revision': case['spec_revision'],
                'dependency_admission': self.admit(case_id, self._specs[case_id].get('current_task', 'solve'))}

    def record_calibration_fit(self, case_id, *, parameter_id, value, unit, target_claim_id,
                               method, run_id, data_ids, bounds=None):
        case = self.store.get(case_id)
        run = case['runs'].get(run_id, {})
        if (run.get('status') not in ('PASS', 'COMPLETED', 'SUCCESS')
                or run.get('model_revision') != case['model_revision']
                or run.get('spec_revision') != case['spec_revision']):
            raise ValueError("current recorded calibration run required")
        ledger = CalibrationLedger.from_snapshot(case.get('calibration_ledger'))
        record = ledger.fit(parameter_id=parameter_id, value=value, unit=unit,
                            target_claim_id=target_claim_id, method=method, run_id=run_id,
                            bounds=bounds, data_ids=data_ids, model_revision=case['model_revision'],
                            spec_revision=case['spec_revision'])
        case['calibration_ledger'] = ledger.snapshot()
        case.pop('acceptance_result', None)
        self.store.save(case)
        return record

    def record_calibration_holdout(self, case_id, *, parameter_id, claim_id, partition,
                                   holdout_run_id, score, evidence_paths, used_for_refit=False):
        case = self.store.get(case_id)
        run = case['runs'].get(holdout_run_id, {})
        if (run.get('status') not in ('PASS', 'COMPLETED', 'SUCCESS')
                or run.get('model_revision') != case['model_revision']
                or run.get('spec_revision') != case['spec_revision']):
            raise ValueError("current recorded hold-out run required")
        ledger = CalibrationLedger.from_snapshot(case.get('calibration_ledger'))
        record = ledger.record_holdout(parameter_id=parameter_id, claim_id=claim_id, partition=partition,
                                       frozen_parameter_ids=[parameter_id], frozen_model_revision=case['model_revision'],
                                       holdout_run_id=holdout_run_id, score=score, evidence_paths=evidence_paths,
                                       used_for_refit=used_for_refit)
        case['calibration_ledger'] = ledger.snapshot()
        case.pop('acceptance_result', None)
        self.store.save(case)
        return record

    def resolve_decision(self, case_id: str, decision_id: str, action: str, **payload) -> dict:
        case = self.store.get(case_id)
        pending = [d for d in case.get('pending_decisions') or [] if d['decision_id'] != decision_id]
        matched = [d for d in case.get('pending_decisions') or [] if d['decision_id'] == decision_id]
        if not matched:
            raise ValueError('Unknown or already resolved decision')
        if action not in ('select_candidate', 'approve_assumption', 'supply_value'):
            raise ValueError('Unsupported decision action')
        if payload.get('value') is None:
            raise ValueError('A supplied value is required to resolve missing information')
        origin = payload.get('origin') or ('library' if action == 'select_candidate' else 'user_supplied')
        mode = exploration.interaction_mode(self._specs[case_id])
        source_document = None
        if mode is not None:
            gaps = [m for m in self._specs[case_id].get('missing_information', [])
                    if not m.get('resolved') and
                    (m.get('quantity_id') or m['description']) == matched[0]['quantity_id']]
            if (mode != 'HUMAN_PARTICIPATES' or len(gaps) != 1 or
                    gaps[0].get('kind') not in exploration.UA_KINDS or
                    not matched[0].get('requires_user')):
                raise PermissionError('UA scientific user decision unavailable; use conditional planning or actual external authority')
            if (not isinstance(self._user_decision_authority, ReviewAuthority)
                    or not isinstance(payload.get('user_evidence_ref'), str)
                    or not payload['user_evidence_ref'].strip()):
                raise PermissionError('authenticated actual user decision evidence required')
            if origin in {'reported', 'missing'} or (gaps[0].get('unit') is not None and
                    payload.get('unit') != gaps[0]['unit']):
                raise ValueError('user decision cannot invent reported evidence or change declared unit')
            require_verified(self._user_decision_authority, 'ua_user_scientific_decision',
                             dict(case_id=case_id, decision_id=decision_id, action=action,
                                  spec_sha256=content_digest(case['initial_spec']),
                                  spec_revision=case['spec_revision'], payload=copy.deepcopy(payload)))
            source_document = payload['user_evidence_ref']
        rec = self._evidence[case_id].add(
            quantity_id=(matched[0].get('quantity_id') if matched else 'user'),
            value=payload.get('value'), unit=payload.get('unit'),
            origin=origin, certainty=payload.get('certainty') or 'user_confirmed',
            source_type='user', source_document=source_document,
            affects=matched[0].get('affected_tasks') if matched else [])
        if action in ('select_candidate', 'approve_assumption', 'supply_value'):
            rec = self._evidence[case_id].apply_user_decision(
                rec['evidence_id'], action=action, decision='user_approved',
                value=payload.get('value'), unit=payload.get('unit'), origin=origin)
        for item in self._specs[case_id].get('missing_information') or []:
            if (item.get('quantity_id') or item['description']) == matched[0]['quantity_id']:
                item['resolved'] = True
        case.pop('acceptance_result', None)
        if case['workflow_state'] == 'PASS':
            case['workflow_state'] = 'SPEC_COMPILATION'
        case['pending_decisions'] = pending
        case['spec_revision'] = int(case['spec_revision']) + 1
        case['evidence_revision'] = int(case['evidence_revision']) + 1
        case['budgets']['user_question_count'] += 1
        case['evidence_records'] = self._evidence[case_id].all()
        case['spec'] = self._specs.get(case_id) or case.get('spec') or {}
        self.store.save(case)
        if case['workflow_state'] == 'WAITING_FOR_USER' and self.admit(case_id, case['spec'].get('current_task', 'solve'))['success']:
            self.store.transition(case_id, 'SPEC_COMPILATION')
            flushed = self.store.get(case_id)
            flushed['evidence_records'] = self._evidence[case_id].all()
            self.store.save(flushed)
        return rec

    def mutate_model(self, case_id: str, kind: str, note: str = '') -> dict:
        case = self.store.get(case_id)
        case['model_revision'] = int(case['model_revision']) + 1
        invalidated = ['geometry', 'selections', 'material_domains', 'physics_bindings',
                       'mesh', 'numerical', 'scientific']
        case['invalidated_checks'] = invalidated
        case['requires_revalidation'] = True
        if case['workflow_state'] == 'PASS':
            case['workflow_state'] = 'MODEL_BUILD'
        case['last_mutation'] = {'kind': kind, 'note': note, 'model_revision': case['model_revision']}
        self.store.save(case)
        return {'model_revision': case['model_revision'], 'invalidated_checks': invalidated}

    def may_reuse_validation(self, case_id: str, run_id: str, model_revision: int) -> bool:
        case = self.store.get(case_id)
        return (run_id == case.get('current_run_id')
                and model_revision == case['model_revision']
                and case['runs'].get(run_id, {}).get('spec_revision') == case['spec_revision']
                and not case.get('invalidated_checks'))

    def submit_validation(self, case_id: str, layers: dict, required: list[str] | None = None,
                          *, run_id: str | None = None, model_revision: int | None = None,
                          spec_revision: int | None = None) -> dict:
        case = self.store.get(case_id)
        if any(v is not None for v in (run_id, model_revision, spec_revision)):
            run = case['runs'].get(run_id, {})
            if (run_id != case.get('current_run_id') or model_revision != case['model_revision']
                    or spec_revision != case['spec_revision'] or run.get('model_revision') != model_revision
                    or run.get('spec_revision') != spec_revision):
                return {'status': 'STALE', 'layers': layers}
        required = list(layers) if required is None else required
        if set(layers) - set(LAYER_ORDER) or set(required) - set(LAYER_ORDER):
            raise ValueError('Unknown validation layer')
        checks = [{'status': layers.get(name, 'NOT_RUN'), 'required': name in required, 'id': name}
                  for name in LAYER_ORDER]
        status = aggregate(checks)
        case = self.store.get(case_id)
        case['last_validation'] = {'status': status, 'layers': layers,
                                   'run_id': case.get('current_run_id'),
                                   'model_revision': case['model_revision'],
                                   'spec_revision': case['spec_revision']}
        self.store.save(case)
        if status == 'FAIL':
            try:
                self.store.transition(case_id, 'DIAGNOSIS')
            except Exception:
                self.store.force_state(case_id, 'DIAGNOSIS')
            case = self.store.get(case_id)
            case['last_failure'] = {'kind': 'NUMERICAL_FAILURE' if layers.get('numerical') == 'FAIL' else 'CLAIM_MISMATCH',
                                    'layers': layers}
            self.store.save(case)
        elif status == 'PASS':
            try:
                self.store.transition(case_id, 'REOPEN_VERIFY')
            except Exception:
                pass
        return {'status': status, 'layers': layers, 'workflow_state': self.state(case_id)['workflow_state']}

    def block(self, case_id: str, reason: str) -> dict:
        case = self.store.get(case_id)
        case['last_failure'] = {'kind': 'BLOCKED', 'reason': reason}
        self.store.save(case)
        if case['workflow_state'] == 'NEW':
            self.store.transition(case_id, 'BLOCKED')
        else:
            try:
                self.store.transition(case_id, 'BLOCKED')
            except Exception:
                self.store.force_state(case_id, 'BLOCKED')
        return self.state(case_id)

    def force_state(self, case_id: str, target: str) -> dict:
        return self.store.force_state(case_id, target)

    def bind_native_candidate(self, case_id, candidate_id, operation_id, native_run_id, binding):
        """Persist the selected trial on the existing case before native launch.

        This records intent only; the protected resource host, not MCP input,
        owns actual admission and consumption of original native receipts.
        """
        case = self.store.get(case_id)
        bindings = dict(case.get('native_candidate_bindings') or {})
        previous = bindings.get(operation_id)
        if previous is not None:
            if (previous['candidate_id'] != candidate_id or previous['native_run_id'] != native_run_id
                    or previous['binding'] != binding
                    or (native_run_id not in case['runs'] and
                        (previous['model_revision'],previous['spec_revision'],case.get('active_exploration_candidate')) !=
                        (case['model_revision'],case['spec_revision'],candidate_id))):
                raise ValueError('Original native candidate identity changed')
            return previous
        if any(x['native_run_id'] == native_run_id or x['candidate_id'] == candidate_id for x in bindings.values()):
            raise ValueError('Candidate/run already bound to another original operation')
        if case.get('active_exploration_candidate') != candidate_id or not self.admit(case_id, 'solve')['success']:
            raise ValueError('Selected conditional candidate not ready')
        entry = dict(candidate_id=candidate_id, operation_id=operation_id, native_run_id=native_run_id,
                     model_revision=case['model_revision'], spec_revision=case['spec_revision'],
                     binding=copy.deepcopy(binding))
        bindings[operation_id] = entry
        case['native_candidate_bindings'] = bindings
        self.store.save(case)
        return entry

    def consume_native_candidate(self, case_id, operation_id, result, summary_ref):
        """Host-internal consumption of a read-back validated native summary.

        The caller must verify the protected receipt, Coordinator claim and
        original clock first. Not registered as a model-controlled MCP tool.
        Exact repeated consumption is idempotent, including counter updates.
        """
        case = self.store.get(case_id)
        entry = case['native_candidate_bindings'][operation_id]
        run_id = entry['native_run_id']
        if (result.get('operation_id') != operation_id or result.get('native_run_id') != run_id
                or result.get('operation', {}).get('case_id') != case_id
                or result.get('resource_id') != entry['binding']['resource_id']):
            raise ValueError('Native result does not bind original physical case')
        details = {'operation_id':operation_id, 'summary':copy.deepcopy(summary_ref),
                   'job_id':result['job_id'], 'artifacts':copy.deepcopy(result['artifacts']),
                   'clock':copy.deepcopy(result['case_clock']), 'saved':copy.deepcopy(result.get('saved')),
                   'terminal':copy.deepcopy(result.get('terminal'))}
        if run_id in case['runs']:
            old = case['runs'][run_id]
            expected_status = ('NOT_RUN' if result.get('status') == 'NEVER_STARTED_RECONCILED' else
                               'COMPLETED' if result.get('status') == 'OBSERVATION_COMPLETE' else 'FAIL')
            if (old.get('details') != details or old.get('exploration_candidate') != entry['candidate_id']
                    or old.get('status') != expected_status):
                raise ValueError('Conflicting original native summary')
            return old
        if (case['model_revision'],case['spec_revision'],case.get('active_exploration_candidate')) != (
                entry['model_revision'],entry['spec_revision'],entry['candidate_id']):
            raise ValueError('Reconcile native result before selecting another revision')
        never_started = result.get('status') == 'NEVER_STARTED_RECONCILED'
        if never_started and (summary_ref is not None or result.get('artifacts') != []
                or result.get('saved') is not None
                or result.get('case_clock', {}).get('verified_elapsed_ns') != 0
                or result.get('terminal', {}).get('never_started') is not True):
            raise ValueError('Never-started recovery cannot contain native results')
        status = ('NOT_RUN' if never_started else
                  'COMPLETED' if result.get('status') == 'OBSERVATION_COMPLETE' else 'FAIL')
        # One atomic store update includes the result and its counter. A
        # subsequent restart can evaluate/record the same retained run.
        rec = dict(status=status, verified=False, native_receipt_consumed=True, run_id=run_id,
                   details=details, exploration_candidate=entry['candidate_id'],
                   model_revision=entry['model_revision'], spec_revision=entry['spec_revision'])
        case.pop('acceptance_result',None)
        case['runs'][run_id] = rec
        case['current_run_id'] = run_id
        if not never_started:
            case['budgets']['solve_count'] += 1
        case['workflow_state'] = 'VALIDATION' if status == 'COMPLETED' else 'FAIL'
        self.store.save(case)
        return rec

    def archive_native_candidate(self, case_id, operation_id, comparison):
        case = self.store.get(case_id)
        entry = case['native_candidate_bindings'][operation_id]
        run = case['runs'][entry['native_run_id']]
        archive = dict(case.get('native_candidate_archive') or {})
        record = dict(binding=entry, run=run, comparison=copy.deepcopy(comparison))
        if operation_id in archive:
            if archive[operation_id] != record:
                raise ValueError('Original candidate archive differs')
            return archive[operation_id]
        archive[operation_id] = record
        case['native_candidate_archive'] = archive
        self.store.save(case)
        return record

    def record_execution(self, case_id: str, run_id: str, status: str, details: dict | None = None) -> dict:
        case = self.store.get(case_id)
        if status not in ('PASS', 'COMPLETED', 'SUCCESS', 'FAIL', 'BLOCKED', 'NOT_RUN', 'ABORTED', 'PARTIAL', 'recovery_pending'):
            raise ValueError('Unknown execution status')
        if run_id in case['runs']:
            raise ValueError('Run IDs cannot be reused')
        case.pop('acceptance_result', None)
        if case['workflow_state'] == 'PASS':
            case['workflow_state'] = 'VALIDATION'
        if status in ('FAIL', 'ABORTED'):
            case['workflow_state'] = 'FAIL'
        elif status == 'BLOCKED':
            case['workflow_state'] = 'BLOCKED'
        case['runs'][run_id] = {'status': status, 'verified': False, 'run_id': run_id,
                                'details': copy.deepcopy(details or {}),
                                'exploration_candidate': case.get('active_exploration_candidate'),
                                'spec_revision': case['spec_revision'],
                                'model_revision': case['model_revision']}
        case['current_run_id'] = run_id
        case['budgets']['solve_count'] += 1
        self.store.save(case)
        return case['runs'][run_id]

    def bind_selection(self, case_id: str, selection_id: str, empty: bool, allow_empty: bool) -> dict:
        if empty and not allow_empty:
            return {'status': 'BLOCKED', 'selection_id': selection_id, 'fallback': False,
                    'reason': 'Empty required selection'}
        return {'status': 'PASS', 'selection_id': selection_id, 'fallback': False}

    def reopen_verify(self, case_id: str, performed: bool, saved_identity: str | None = None,
                      reopened_identity: str | None = None, observables_match: bool = False) -> dict:
        if not performed:
            return {'status': 'NOT_RUN', 'reopen': 'NOT_RUN',
                    'workflow_state': self.state(case_id)['workflow_state']}
        if not saved_identity or not reopened_identity or saved_identity == reopened_identity:
            return {'status': 'FAIL', 'reopen': 'FAIL', 'reason': 'Reopen identity must be distinct'}
        if not observables_match:
            return {'status': 'FAIL', 'reopen': 'FAIL'}
        try:
            self.store.transition(case_id, 'DELIVERY_READY')
        except Exception:
            self.store.force_state(case_id, 'DELIVERY_READY')
        return {'status': 'PASS', 'reopen': 'PASS', 'saved_identity': saved_identity,
                'reopened_identity': reopened_identity}

    def requires_revalidation(self, case_id: str) -> bool:
        return bool(self.store.get(case_id).get('requires_revalidation'))

    def delivery_report(self, case_id: str) -> dict:
        case = self.state(case_id)
        return {
            'execution_status': case['runs'].get(case.get('current_run_id'), {}).get('status', 'NOT_RUN'),
            'execution_details': case['runs'].get(case.get('current_run_id'), {}).get('details', {}),
            'check_status': self._current_check_status(case),
            'paper_comparison_status': self.acceptance_status(case_id),
            'acceptance_result': case.get('acceptance_result'),
            'delivery_status': 'AVAILABLE',
            'artifacts': case.get('artifacts', []),
            'case_id': case_id, 'final_workflow_state': case['workflow_state'],
            'MPH_path': case.get('current_mph_path'), 'model_revision': case['model_revision'],
            'spec_revision': case['spec_revision'], 'run_id': case.get('current_run_id'),
            'assumptions': case.get('accepted_assumptions'),
            'unresolved_information': case.get('pending_decisions'),
            'repair_count': case['budgets']['repair_count'],
            'solve_count': case['budgets']['solve_count'],
            'failed_baselines': case.get('failed_baselines'),
        }

    _validate_acceptance = staticmethod(validate_acceptance)

    @staticmethod
    def _current_check_status(case):
        result = case.get('last_validation')
        if not result:
            return 'NOT_RUN'
        if any(result.get(key) != case.get(key) for key in ('model_revision', 'spec_revision')) or result.get('run_id') != case.get('current_run_id'):
            return 'STALE'
        return result['status']

    def acceptance_status(self, case_id):
        case = self.state(case_id)
        if not case.get('spec', {}).get('acceptance_spec'):
            return 'NOT_CONFIGURED'
        result = case.get('acceptance_result')
        if not result:
            return 'NOT_RUN'
        if any(result[key] != case[key] for key in ('model_revision', 'spec_revision')) or result['run_id'] != case.get('current_run_id'):
            return 'STALE'
        return result['status']

    def evaluate_acceptance(self, case_id: str, run_id: str, model_revision: int,
                            spec_revision: int, observations: dict) -> dict:
        case = self.state(case_id)
        contract = case.get('spec', {}).get('acceptance_spec')
        if not contract:
            return {'status': 'NOT_CONFIGURED', 'criteria': []}
        run = case['runs'].get(run_id, {})
        if (run_id != case.get('current_run_id') or model_revision != case['model_revision']
                or spec_revision != case['spec_revision'] or run.get('model_revision') != model_revision
                or run.get('spec_revision') != spec_revision):
            return {'status': 'STALE', 'criteria': []}
        checks = []
        for criterion in contract['criteria']:
            obs = observations.get(criterion['id'])
            check = {'id': criterion['id'], 'status': 'NOT_RUN', 'criterion': criterion,
                     'evidence_authentication': 'caller_supplied_unverified'}
            if obs is not None:
                value = obs.get('value') if isinstance(obs, dict) else None
                if (isinstance(value, bool) or not isinstance(value, (int, float))
                        or not math.isfinite(value) or obs.get('unit') != criterion['unit']):
                    check['status'] = 'FAIL'
                    check['reason'] = 'Invalid value or mismatched unit'
                else:
                    error = abs(value - criterion['reference'])
                    if criterion['metric'] == 'relative_error':
                        error /= abs(criterion['reference'])
                    check.update(status='PASS' if error < criterion['tolerance'] else 'FAIL',
                                 error=error, observation=obs)
            checks.append(check)
        status = aggregate([{**c, 'required': True} for c in checks])
        if run.get('status') not in ('PASS', 'COMPLETED', 'SUCCESS'):
            status = 'BLOCKED'
        numeric_status = status
        candidate = next((x for x in case.get('exploration_candidates', [])
                          if x['candidate_id'] == run.get('exploration_candidate')), None)
        beliefs = list((case.get('spec') or {}).get('parameter_beliefs') or [])
        if candidate:
            beliefs.extend(dict(a, parameter_id=a['quantity_id']) for a in candidate['assignments'])
        ledger = CalibrationLedger.from_snapshot(case.get('calibration_ledger'))
        beliefs.extend(ledger.parameters())
        if status == 'PASS':
            scientific = evaluate_scientific_validity(execution_status='PASS', numerical_status='PASS',
                parameter_beliefs=beliefs, required_checks_status='PASS', calibration_ledger=ledger,
                model_revision=model_revision, spec_revision=spec_revision, holdout_run_id=run_id)
            if scientific['scientific_status'] != 'PASS':
                status = scientific['scientific_status']
            if status == 'PASS' and (candidate or (exploration.enabled(case.get('spec') or {}) and any(
                    not m.get('resolved') and ('claim_validation' in (m.get('affects') or [])
                                               or 'solve' in (m.get('affects') or []))
                    for m in (case.get('spec') or {}).get('missing_information', [])))):
                status = 'CONDITIONAL'
        result = {'status': status, 'criteria': checks, 'run_id': run_id,
                  'model_revision': model_revision, 'spec_revision': spec_revision,
                  'scope': 'configured_criteria_only', 'evidence_authentication': 'caller_supplied_unverified',
                  'numeric_comparison_status': numeric_status, 'conditional_exploration': bool(candidate),
                  'final_scientific_pass': False}
        case['acceptance_result'] = result
        self.store.save(case)
        return result

    def deliver(self, case_id: str, artifacts: list[dict] | None = None) -> dict:
        """Record deliverable paths, including failed models/logs, without judging success."""
        case = self.state(case_id)
        case['artifacts'] = list(artifacts or [])
        self.store.save(case)
        return self.delivery_report(case_id)
