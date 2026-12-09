"""Durable exclusion for participating native Runtime operations.

Not a sandbox: operators, the local database and its parent directory are trusted.
Unregistered installations are outside this coordination domain.
"""
import functools
import hashlib
import json
import os
from pathlib import Path
import threading
from uuid import uuid4

from .coordination import Coordinator, CoordinationError


def blocked(error):
    return {'success': False, 'status': 'BLOCKED', 'error': str(error)}


class UnresolvedPendingHistory(CoordinationError):
    def __init__(self, pending):
        super().__init__('UNRESOLVED_RECOVERY_JOBS')
        self.pending = pending

    def response(self):
        return dict(blocked(self), recovery_pending=self.pending,
                    next_step='Check original job and resource evidence through the existing recovery path.')


def configure(runtime):
    runtime.tool_role = os.getenv('COMSOL_TOOL_ROLE', 'operator')
    runtime.coordination_path = os.getenv('PAPER2SIMU_COORDINATION_DB')
    runtime.resource_id = os.getenv('PAPER2SIMU_RESOURCE_ID')
    runtime.executor_id = os.getenv('PAPER2SIMU_EXECUTOR_ID')
    runtime.isolated_enabled = os.getenv('PAPER2SIMU_ALLOW_ISOLATED') == '1'
    runtime.reconciliation_trust = os.getenv('PAPER2SIMU_RECONCILIATION_TRUST')
    runtime.legacy_isolated_migration = os.getenv('PAPER2SIMU_LEGACY_ISOLATED_MIGRATION') == '1'
    runtime.require_a04_gate = os.getenv('PAPER2SIMU_REQUIRE_A04_GATE') == '1'
    runtime._native_context = threading.local()


def coordination_configuration(runtime):
    """Configuration presence only, no DB access, grant or resource observation."""
    path = bool(runtime.coordination_path)
    resource = bool(runtime.resource_id)
    ordinary_required = bool(path or resource or runtime.reconciliation_trust
                             or getattr(runtime, 'legacy_isolated_migration', False))
    if path and resource:
        ordinary_state = isolated_state = 'CONFIGURED_UNVERIFIED'
    else:
        ordinary_state = 'REQUIRED_MISSING' if ordinary_required else 'UNCONFIGURED_OPTIONAL'
        isolated_state = 'REQUIRED_MISSING'
    return {'db_path_present': path, 'resource_id_present': resource,
            'ordinary_state': ordinary_state, 'isolated_state': isolated_state,
            'resource_occupancy': 'UNKNOWN', 'write_admission': 'NOT_EVALUATED'}


def admission_failure(runtime, error, scope):
    result = blocked(error)
    result.update(failure_scope=scope, native_execution_attempted=False,
                  resource_occupancy='UNKNOWN', write_admission=(
                      'DENIED' if scope == 'ORDINARY_NATIVE_ADMISSION' else 'NOT_EVALUATED'),
                  coordination_configuration=coordination_configuration(runtime))
    return result


def coordinator(runtime, required=False, enroll=False):
    if not runtime.coordination_path and not runtime.resource_id and not required and not runtime.reconciliation_trust and not getattr(runtime, 'legacy_isolated_migration', False):
        return None
    if not runtime.coordination_path or not runtime.resource_id:
        raise CoordinationError('COORDINATION_CONFIGURATION_REQUIRED')
    if not Path(runtime.coordination_path).is_absolute():
        raise CoordinationError('ABSOLUTE_COORDINATION_PATH_REQUIRED')
    c = Coordinator(runtime.coordination_path, runtime.resource_id)
    if enroll and runtime.tool_role == 'operator':
        if runtime.output_root in c.roots() and not runtime.output_root.is_dir():
            raise CoordinationError('HISTORY_ROOT_UNAVAILABLE: '+str(runtime.output_root))
        runtime.output_root.mkdir(parents=True, exist_ok=True)
        c.register_root(runtime.output_root)
    return c


def case_admission(runtime, case_id):
    """Use the resource's original clock even from a root without a local clock."""
    from .case_clock import admission
    c = coordinator(runtime)
    if c and case_id and any(j['kind']=='native_solve' and j['request'].get('case_id')==case_id for j in c.inspect()):
        return {'allowed':False,'error':'NATIVE_SOLVE_CLOCK_CASE_ALREADY_BOUND'}
    bound = c.case(case_id) if c and case_id else None
    path = Path(bound['clock_path']) if bound else runtime.case_clock_path
    if bound or runtime.case_clock_required or path.exists():
        gate = admission(path, case_id)
        if gate['allowed'] and c:
            c.bind_case(case_id, path, gate['clock'])
        return gate
    return {'allowed': True}


def read_history_record(raw):
    row = json.loads(raw)
    if not isinstance(row, dict):
        raise ValueError('historical record must be an object')
    for field in ('job_id', 'operation_id', 'coordination_job_id', 'status'):
        if row.get(field) is not None and not isinstance(row[field], str):
            raise ValueError('invalid historical ' + field)
    return row


def check_history(roots, jobs, operation_id=None, receipts=None, legacy_receipts=None,
                  *, current_records=None):
    # Only the actual protected baseline host supplies a verified current
    # resource projection. This is not a historical release receipt.
    current_records = current_records or {}
    seen_current = set()
    if set(current_records) & set(receipts or {}):
        raise CoordinationError("CURRENT_AND_HISTORICAL_SCOPE_OVERLAP")
    legacy_receipts = legacy_receipts or {}
    legacy_ops = {s['operation_id'] for s in legacy_receipts.values()}
    if len(legacy_ops) != len(legacy_receipts) or operation_id in legacy_ops:
        raise CoordinationError('LEGACY_OPERATION_CONFLICT')
    known = {j['job_id']: j for j in jobs}
    operations = {j['operation_id'] for j in jobs}
    seen = set()
    seen_jobs = set()
    seen_legacy = set()
    for root in roots:
        if not root.is_dir():
            raise CoordinationError('HISTORY_ROOT_UNAVAILABLE: '+str(root))
        # Explicit enumeration propagates permission/I/O errors; glob can hide them.
        entries = {p.name: p for p in root.iterdir()}
        manifests = entries.get('job-manifests')
        for path in ([] if manifests is None else manifests.iterdir()):
            if path.suffix != '.json':
                continue
            try:
                original = path.read_bytes()
                row = read_history_record(original)
                if row['job_id'] != path.stem:
                    raise ValueError('identity mismatch')
                if row['job_id'] in seen_jobs:
                    raise ValueError('duplicate historical job identity')
                seen_jobs.add(row['job_id'])
                op = row.get('operation_id')
                if op and (op in seen or op in legacy_ops):
                    raise ValueError('duplicate historical operation')
                if op:
                    seen.add(op)
                if row.get('coordination_job_id') in known:
                    claim = known[row['coordination_job_id']]
                    req = claim['request']
                    if (claim['kind'] != 'shared_job' or claim['owner'] != row.get('runtime_id')
                            or req.get('native_job_id') != row['job_id']
                            or Path(req.get('output_root', '')) != root
                            or (op and claim['operation_id'] != op)):
                        raise ValueError('misbound coordinated history')
                    continue
                if op and (op in operations or op == operation_id):
                    raise ValueError('unlinked duplicate operation')
                if row.get('coordination_job_id'):
                    raise ValueError('unlinked coordinated history')
                if receipts and path in receipts:
                    if receipts[path]['manifest_sha256'] != hashlib.sha256(original).hexdigest():
                        raise ValueError('manifest changed during admission')
                    continue
                if path in current_records:
                    current = current_records[path]
                    if (row.get('status') != 'failed' or current['historical_outcome'] != 'failed'
                            or current['job_id'] != row['job_id'] or current['operation_id'] != op
                            or current['manifest_sha256'] != hashlib.sha256(original).hexdigest()):
                        raise ValueError('current resource association drift')
                    seen_current.add(path)
                    continue
                if row.get('status') not in {'completed', 'cancelled'}:
                    raise ValueError('unresolved historical native state')
            except (OSError, ValueError, KeyError) as exc:
                raise CoordinationError('HISTORY_UNRESOLVED: '+str(path)) from exc
        isolated = entries.get('isolated-jobs')
        for folder in ([] if isolated is None else isolated.iterdir()):
            if not folder.is_dir():
                continue
            try:
                row = read_history_record((folder/'request.json').read_bytes())
                if folder in legacy_receipts:
                    statement = legacy_receipts[folder]
                    op = statement['operation_id']
                    if (row.get('operation_id') != op or op in seen or op in operations
                            or row.get('job_id') or row.get('owner')
                            or hashlib.sha256((folder/'request.json').read_bytes()).hexdigest() != statement['request_sha256']
                            or hashlib.sha256((folder/'state.json').read_bytes()).hexdigest() != statement['state_sha256']):
                        raise ValueError('legacy mapping conflict or drift')
                    seen.add(op)
                    seen_legacy.add(folder)
                    continue
                claim = known.get(row.get('job_id'))
                if row.get('operation_id') in legacy_ops:
                    raise ValueError('legacy operation collides with coordinated history')
                if (not claim or claim['kind'] != 'isolated'
                        or Path(claim['request'].get('output_root', '')) != root
                        or claim['operation_id'] != row.get('operation_id')
                        or claim['owner'] != row.get('owner') or folder.name != claim['job_id']):
                    raise ValueError('unregistered isolated history')
            except (OSError, ValueError) as exc:
                raise CoordinationError('HISTORY_UNRESOLVED: '+str(folder)) from exc
    if seen_legacy != set(legacy_receipts):
        raise CoordinationError('LEGACY_MAPPING_ORIGINAL_MISSING')
    if seen_current != set(current_records):
        raise CoordinationError('CURRENT_RESOURCE_ORIGINAL_MISSING_OR_MISBOUND')


def history_receipts(runtime, c, roots):
    if not runtime.reconciliation_trust:
        return {}
    from .historical_ledger import verified_history
    return verified_history(c, roots, runtime.reconciliation_trust)


def legacy_receipts(runtime, c, roots):
    if not getattr(runtime, 'legacy_isolated_migration', False):
        return {}
    if not runtime.reconciliation_trust:
        raise CoordinationError('LEGACY_MIGRATION_TRUST_REQUIRED')
    from .legacy_isolated_migration import verified_history
    return verified_history(c, roots, runtime.reconciliation_trust)


def ordinary_local_recovery_enabled(runtime):
    # Existing explicit strict policies are not migrated by this path.
    return (runtime.tool_role == 'operator'
            and not getattr(runtime, 'require_a04_gate', False)
            and not getattr(runtime, 'reconciliation_trust', None)
            and not getattr(runtime, 'legacy_isolated_migration', False))


def _released_terminal_for_other_case(root, job, claim, next_case_id):
    """Use the existing terminal release without clearing the history row."""
    case = job.get('task_case_id')
    operation = job.get('operation_id')
    if (not isinstance(next_case_id, str) or not next_case_id.strip()
            or not isinstance(case, str) or not case.strip() or case == next_case_id
            or not isinstance(operation, str) or not operation.strip()
            or not claim or claim['kind'] != 'shared_job' or not claim['released']
            or claim['state'] not in {'running', 'stopping'}):
        return False
    proof = claim['proof'] or {}
    evidence = proof.get('evidence')
    if (proof.get('native_stopped') is not True or 'never_started' in proof
            or not ((isinstance(evidence, str) and evidence.strip())
                    or (isinstance(evidence, dict) and evidence))):
        return False

    jid = job['job_id']
    if not isinstance(jid, str) or not jid or Path(jid).name != jid:
        return False
    original = json.loads((root / 'job-manifests' / (jid + '.json')).read_bytes())
    fields = ('job_id', 'operation_id', 'runtime_id', 'coordination_job_id',
              'task_case_id', 'request')
    if (not isinstance(original, dict)
            or any(original.get(key) != job.get(key) for key in fields)
            or original.get('status') != job.get('previous_status', 'recovery_pending')
            or not isinstance(original.get('request'), dict)):
        return False

    request = claim['request']
    return (claim['owner'] == original['runtime_id']
            and claim['operation_id'] == operation
            and request.get('native_job_id') == jid
            and Path(request.get('output_root', '')) == root
            and request.get('task_case_id') == case
            and request.get('request') == original['request'])


def unresolved_pending_history(runtime, pending, next_case_id):
    """Determine which Runtime projections still need evidence for this case.

    Admission still reserves through the Coordinator under its write lock.
    No pending status, manifest, receipt, or release row is changed here.
    """
    c = coordinator(runtime)
    if c is None:
        return pending
    with c.history_snapshot() as (roots, rows):
        receipts = history_receipts(runtime, c, roots)
        return _pending_in_resource(runtime, pending, next_case_id, roots, rows, receipts)


def _pending_in_resource(runtime, pending, next_case_id, roots, rows, receipts):
    root = runtime.output_root
    if root not in roots:
        return pending
    claims = {row['job_id']: row for row in rows}
    ordinary = ordinary_local_recovery_enabled(runtime)
    unresolved = []
    for jid in pending:
        job = runtime.jobs[jid]
        if job.get('historical'):
            if root / 'job-manifests' / (jid + '.json') in receipts:
                continue
            if (ordinary and _released_terminal_for_other_case(
                    root, job, claims.get(job.get('coordination_job_id')), next_case_id)):
                continue
        unresolved.append(jid)
    return unresolved


def recover_local_reserved(runtime, c=None):
    """Recover only pre-native ordinary shared claims with OS exit evidence.

    Called on authorized ordinary admission, not metadata queries. Original
    reservations and events survive. Coordinator.release rechecks reserved
    state in its write transaction, so a racing launch cannot be released.
    A remote/missing identity, existing strict policy or any native launch
    phase stays fenced. No process is killed by this path.
    """
    if not ordinary_local_recovery_enabled(runtime):
        return
    c = c or coordinator(runtime)
    if c is None:
        return
    from .journal_reconciliation import observe_original_launcher_exit
    with c.history_snapshot() as (roots, rows):
        reserved = [row for row in rows if not row['released'] and row['state'] == 'reserved'
                    and row['kind'] in {'shared_job', 'shared_call'}]
    for row in reserved:
        req = row['request']
        if (Path(req.get('output_root', '')) not in roots
                or req.get('prelaunch_recovery') != 'ordinary-local/1'):
            continue
        observation = observe_original_launcher_exit(req.get('launcher_identity'))
        if observation is None:
            continue
        proof = {'never_started': True, 'evidence': {
            'source': 'ordinary-local-reserved/1',
            'resource_id': c.resource_id, 'job_id': row['job_id'],
            'operation_id': row['operation_id'], 'owner': row['owner'],
            'claim_phase': 'reserved', 'observation': observation,
            'native_entry_fence': 'Coordinator requires active launching transition before native invocation',
        }}
        try:
            c.release(row['job_id'], row['owner'], proof)
        except CoordinationError:
            # A concurrent transition/release or a transaction failure must
            # not be mistaken for successful recovery. Admission rechecks.
            continue


def reserve(runtime, operation_id, request, kind, *, pending_history=()):
    if getattr(runtime, 'require_a04_gate', False):
        raise CoordinationError('A04_SCOPED_ENDPOINT_REQUIRED')
    if runtime.tool_role != 'operator':
        raise CoordinationError('ROLE_FORBIDDEN')
    c = coordinator(runtime, enroll=True)
    if c is None:
        if pending_history:
            raise UnresolvedPendingHistory(pending_history)
        return None
    # The queue recovers before projecting its immutable original manifests.
    # Other entry points come directly through this reservation boundary.
    if kind != 'shared_job':
        recover_local_reserved(runtime, c)
    if kind in {'shared_job', 'shared_call'} and ordinary_local_recovery_enabled(runtime):
        from .journal_reconciliation import local_launcher_identity
        identity = local_launcher_identity()
        if identity is not None:
            request = dict(request, prelaunch_recovery='ordinary-local/1',
                           launcher_identity=identity)
    def admission(roots, jobs):
        receipts = history_receipts(runtime, c, roots)
        legacy = legacy_receipts(runtime, c, roots)
        if pending_history:
            unresolved = _pending_in_resource(
                runtime, pending_history, request.get('task_case_id'), roots, jobs, receipts)
            if unresolved:
                raise UnresolvedPendingHistory(unresolved)
        check_history(roots, jobs, operation_id, receipts, legacy)
        if kind != 'shared_call':
            budget = runtime._submission_budget(len(runtime._active_jobs()), coordinated_jobs=jobs, receipts=receipts, legacy_receipts=legacy)
            if not budget['can_submit']:
                raise CoordinationError('SUBMISSION_BUDGET_EXHAUSTED: '+','.join(budget['block_reasons']))
    return c.reserve(operation_id, request, runtime.runtime_id, kind, check_history=admission)


def invoke(runtime, function, *args, claim=None, **kwargs):
    """Reentrant only on the thread currently executing this owned native call."""
    if getattr(runtime, 'require_a04_gate', False):
        return blocked('A04_SCOPED_ENDPOINT_REQUIRED')
    if runtime.tool_role != 'operator':
        return blocked('ROLE_FORBIDDEN')
    context = runtime._native_context
    if getattr(context, 'active', False):
        return function(*args, **kwargs)
    try:
        c = coordinator(runtime)
        if c is None:
            return function(*args, **kwargs)
        claim = claim or reserve(runtime, 'call-'+uuid4().hex,
                                 {'function': getattr(function, '__name__', type(function).__name__),
                                  'output_root': str(runtime.output_root)}, 'shared_call')
        c.transition(claim['job_id'], runtime.runtime_id, 'launching')
        c.transition(claim['job_id'], runtime.runtime_id, 'running')
    except (ValueError, OSError) as exc:
        return admission_failure(runtime, exc, 'ORDINARY_NATIVE_ADMISSION')
    context.active = True
    context.uncertain = False
    try:
        result = function(*args, **kwargs)
        # An error can be a lost native reply. Arbitrary operator code may spawn
        # background work, so it cannot prove idle merely by returning.
        failed = isinstance(result, dict) and (result.get('success') is False
            or result.get('connection_state') in {'unknown', 'busy', 'dead'}
            or result.get('status') in {'BLOCKED', 'unknown', 'recovery_pending'}
            or ('connected' in result and result['connected'] is None))
        if not failed and not context.uncertain:
            c.release(claim['job_id'], runtime.runtime_id,
                      {'native_stopped': True, 'evidence': 'Owned synchronous shared call returned'})
        return result
    finally:
        context.active = False


def native_entry(function):
    @functools.wraps(function)
    def guarded(self, *args, **kwargs):
        def operation():
            if function.__name__ == 'execute_code':
                self._native_context.uncertain = True
            return function(self, *args, **kwargs)
        operation.__name__ = function.__name__
        return invoke(self, operation)
    return guarded
