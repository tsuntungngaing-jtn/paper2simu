"""Persistent controller state. Exact state names are DESIGN_POLICY."""
from __future__ import annotations

import json
import os
import tempfile
import hashlib
from copy import deepcopy
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from threading import RLock

STATES = (
    'NEW', 'EVIDENCE_INTAKE', 'SPEC_COMPILATION', 'WAITING_FOR_USER', 'MODEL_BUILD',
    'PRECHECK', 'SOLVE_READY', 'SOLVING', 'VALIDATION', 'DIAGNOSIS', 'REPAIR_READY',
    'REPAIRING', 'REOPEN_VERIFY', 'DELIVERY_READY', 'PASS', 'FAIL', 'BLOCKED',
    'BUDGET_EXHAUSTED', 'CALIBRATED_NOT_INDEPENDENTLY_VALIDATED',
)

TRANSITIONS = {
    'NEW': {'EVIDENCE_INTAKE', 'WAITING_FOR_USER', 'BLOCKED'},
    'EVIDENCE_INTAKE': {'SPEC_COMPILATION', 'WAITING_FOR_USER', 'BLOCKED', 'FAIL'},
    'SPEC_COMPILATION': {'WAITING_FOR_USER', 'MODEL_BUILD', 'BLOCKED', 'FAIL'},
    'WAITING_FOR_USER': {'EVIDENCE_INTAKE', 'SPEC_COMPILATION', 'BLOCKED', 'FAIL'},
    'MODEL_BUILD': {'PRECHECK', 'WAITING_FOR_USER', 'FAIL', 'BLOCKED'},
    'PRECHECK': {'SOLVE_READY', 'MODEL_BUILD', 'FAIL', 'BLOCKED', 'WAITING_FOR_USER'},
    'SOLVE_READY': {'SOLVING', 'BLOCKED', 'FAIL'},
    'SOLVING': {'VALIDATION', 'FAIL', 'BLOCKED'},
    'VALIDATION': {'DIAGNOSIS', 'REOPEN_VERIFY', 'FAIL', 'BLOCKED', 'DELIVERY_READY'},
    'DIAGNOSIS': {'REPAIR_READY', 'WAITING_FOR_USER', 'EVIDENCE_INTAKE', 'SPEC_COMPILATION',
                  'MODEL_BUILD', 'FAIL', 'BLOCKED'},
    'REPAIR_READY': {'REPAIRING', 'WAITING_FOR_USER', 'BUDGET_EXHAUSTED'},
    'REPAIRING': {'PRECHECK', 'MODEL_BUILD', 'VALIDATION', 'FAIL', 'BUDGET_EXHAUSTED'},
    'REOPEN_VERIFY': {'DELIVERY_READY', 'FAIL', 'BLOCKED'},
    'DELIVERY_READY': {'PASS', 'FAIL'},
    'FAIL': {'DIAGNOSIS', 'REPAIR_READY', 'WAITING_FOR_USER', 'EVIDENCE_INTAKE', 'SPEC_COMPILATION',
             'MODEL_BUILD', 'BLOCKED', 'BUDGET_EXHAUSTED'},
    'BLOCKED': {'WAITING_FOR_USER', 'EVIDENCE_INTAKE', 'SPEC_COMPILATION', 'FAIL'},
    'BUDGET_EXHAUSTED': set(),
    'PASS': set(),
    'CALIBRATED_NOT_INDEPENDENTLY_VALIDATED': {'DELIVERY_READY', 'FAIL'},
}


class INVALID(ValueError):
    """Illegal workflow transition."""


class CaseSnapshot(dict):
    """Detached in-memory read version; metadata is never persisted in JSON."""
    def __init__(self, case, expected):
        super().__init__(deepcopy(case))
        self.expected = expected


class WorkflowStore:
    def __init__(self, root: str | Path, *, case_ids=None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._cases: dict[str, dict[str, Any]] = {}
        self._snapshots: dict[str, bytes] = {}
        self._cache_lock = RLock()
        self._load_all(case_ids)

    def _path(self, case_id: str) -> Path:
        if (not isinstance(case_id, str) or not case_id or case_id in ('.', '..')
                or Path(case_id).name != case_id or '/' in case_id or '\\' in case_id):
            raise INVALID('Invalid case identity')
        return self.root / f'{case_id}.json'

    def _load_all(self, case_ids=None):
        paths = self.root.glob('*.json') if case_ids is None else (self._path(cid) for cid in case_ids)
        for path in paths:
            if case_ids is not None and not path.exists():
                continue
            raw = path.read_bytes()
            data = json.loads(raw)
            case_id = data['case_id']
            if path != self._path(case_id) or case_id in self._cases:
                raise INVALID('Original case identity conflicts with snapshot')
            self._cases[case_id] = data
            self._snapshots[case_id] = raw

    @contextmanager
    def _case_lock(self, case_id):
        # A persistent lock name is not a grant or a second ledger. Never
        # unlink it: a replacement inode would permit concurrent writers.
        target = self._path(case_id)
        lock = self.root / ('.case-lock-' + hashlib.sha256(
            target.name.casefold().encode('utf-8')).hexdigest())
        flags = os.O_CREAT | os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0)
        with os.fdopen(os.open(lock, flags, 0o600), 'r+b') as stream:
            if os.name == 'nt':
                import msvcrt
                if os.fstat(stream.fileno()).st_size == 0:
                    stream.write(bytes(1))
                    stream.flush()
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                try:
                    yield
                finally:
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                try:
                    yield
                finally:
                    fcntl.flock(stream.fileno(), fcntl.LOCK_UN)

    def _write(self, case: dict, *, creating=False):
        case_id = case['case_id']
        target = self._path(case_id)
        if not creating and not isinstance(case, CaseSnapshot):
            raise INVALID('Original versioned case snapshot required')
        expected = None if creating else case.expected
        candidate = deepcopy(dict(case))
        raw = json.dumps(candidate, indent=2, sort_keys=True, allow_nan=False).encode('utf-8')
        with self._case_lock(case_id):
            current = target.read_bytes() if target.exists() else None
            if current != expected:
                raise INVALID('Original case snapshot changed; reload and reconcile before writing')
            fd, name = tempfile.mkstemp(prefix='.case-', suffix='.tmp', dir=self.root)
            try:
                with os.fdopen(fd, 'wb') as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(name, target)
            finally:
                if os.path.exists(name):
                    os.unlink(name)
            with self._cache_lock:
                self._snapshots[case_id] = raw
                self._cases[case_id] = candidate
                if isinstance(case, CaseSnapshot):
                    case.expected = raw

    def contains(self, case_id: str) -> bool:
        return case_id in self._cases or self._path(case_id).exists()

    def create(self, case_id: str, **extra) -> dict:
        if case_id in self._cases or self._path(case_id).exists():
            raise INVALID('Original case exists; resume without resetting budgets')
        case = {
            'case_id': case_id, 'workflow_state': 'NEW', 'evidence_revision': 1,
            'spec_revision': 1, 'model_revision': 1, 'current_model_identity': None,
            'current_mph_path': None, 'current_run_id': None, 'study_id': None,
            'solver_id': None, 'solution_id': None, 'dataset_id': None,
            'accepted_assumptions': [], 'pending_decisions': [], 'invalidated_checks': [],
            'last_failure': None, 'repair_history': [], 'failed_baselines': [],
            'runs': {}, 'budgets': {'build_count': 0, 'solve_count': 0, 'repair_count': 0,
                                    'user_question_count': 0, 'calibration_run_count': 0,
                                    'max_builds': extra.get('max_builds', 20),
                                    'max_solves': extra.get('max_solves', 20),
                                    'max_repairs': extra.get('max_repairs', 10),
                                    'max_user_questions': extra.get('max_user_questions', 20)},
            'timestamps': {}, 'requires_revalidation': False, **extra,
        }
        self._write(case, creating=True)
        return self.get(case_id)

    def get(self, case_id: str) -> dict:
        with self._cache_lock:
            return CaseSnapshot(self._cases[case_id], self._snapshots[case_id])

    def save(self, case: dict):
        if case['case_id'] not in self._cases:
            raise INVALID('Original case not loaded')
        self._write(case)

    def transition(self, case_id: str, target: str) -> dict:
        case = self.get(case_id)
        current = case['workflow_state']
        if target not in TRANSITIONS.get(current, set()):
            raise INVALID(f'Cannot transition {current} -> {target}')
        if target == 'PASS':
            result = case.get('acceptance_result') or {}
            if case.get('runs', {}).get(case.get('current_run_id'), {}).get('exploration_candidate'):
                raise INVALID('Conditional candidate cannot certify strict reproduction PASS')
            if (not case.get('spec', {}).get('acceptance_spec') or result.get('status') != 'PASS'
                    or result.get('run_id') != case.get('current_run_id')
                    or result.get('model_revision') != case['model_revision']
                    or result.get('spec_revision') != case['spec_revision']):
                raise INVALID('PASS requires current explicit acceptance criteria and passing evidence')
            required = case['spec']['acceptance_spec'].get('required_checks', [])
            validation = case.get('last_validation') or {}
            if required and (validation.get('run_id') != case.get('current_run_id')
                    or validation.get('model_revision') != case['model_revision']
                    or validation.get('spec_revision') != case['spec_revision']
                    or any(validation.get('layers', {}).get(name) != 'PASS' for name in required)):
                raise INVALID('PASS requires current passing checks declared by the task')
        case['workflow_state'] = target
        self._write(case)
        return deepcopy(case)

    def force_state(self, case_id: str, target: str) -> dict:
        """Test/helper only: set state without a transition check."""
        if target not in STATES:
            raise INVALID(target)
        case = self.get(case_id)
        case['workflow_state'] = target
        self._write(case)
        return deepcopy(case)
