"""Durable exclusion for participating native Runtime operations.

Not a sandbox: operators, the local database and its parent directory are trusted.
Unregistered installations are outside this coordination domain.
"""
import functools
import hashlib
import json
from pathlib import Path
from uuid import uuid4

from .coordination import Coordinator, CoordinationError


def blocked(error):
    return {'success': False, 'status': 'BLOCKED', 'error': str(error)}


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
                            or ('task_case_id' in req and req['task_case_id'] != row.get('task_case_id'))
                            or ('request' in req and req['request'] != row.get('request'))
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


def released_history_for_case(root, job, claim, next_case_id, original_bytes, *, bound_case):
    """Read-only projection of an already settled resource claim.

    This does not adjudicate scientific results, release a claim, clear a
    same-case budget, or authorize a launch. Same-case continuation requires an existing original clock binding. Unknown and unlinked
    legacy history still needs the original evidence-based recovery path.
    """
    if (not job.get('historical') or job.get('status') != 'recovery_pending'
            or not isinstance(next_case_id, str) or not next_case_id.strip()
            or not claim or claim.get('kind') != 'shared_job'
            or claim.get('released') is not True):
        return False
    case = job.get('task_case_id')
    op = job.get('operation_id')
    if (not isinstance(case, str) or not case.strip() or (case == next_case_id and (not bound_case
                or claim['request'].get('dispatch_case_clock') != bound_case))
            or not isinstance(op, str) or not op.strip()):
        return False
    proof = claim.get('proof')
    if not isinstance(proof, dict):
        return False
    evidence = proof.get('evidence')
    terminal = (claim.get('state') in {'running', 'stopping'}
                and proof.get('native_stopped') is True and 'never_started' not in proof
                and ((isinstance(evidence, str) and bool(evidence.strip()))
                     or (isinstance(evidence, dict) and bool(evidence))))
    never_started = (claim.get('state') == 'reserved'
                     and proof.get('never_started') is True and 'native_stopped' not in proof)
    if not (terminal or never_started):
        return False
    jid = job['job_id']
    if Path(jid).name != jid:
        return False
    original = json.loads(original_bytes)
    fields = ('job_id', 'operation_id', 'runtime_id', 'coordination_job_id',
              'task_case_id', 'request')
    if (not isinstance(original, dict) or any(original.get(k) != job.get(k) for k in fields)
            or original.get('status') != job.get('previous_status', 'recovery_pending')):
        return False
    if never_started and original.get('status') != 'queued':
        # A legacy record claiming it ran contradicts never-started proof.
        return False
    req = claim['request']
    return (claim['job_id'] == original['coordination_job_id']
            and claim['owner'] == original['runtime_id']
            and claim['operation_id'] == op
            and req.get('native_job_id') == jid
            and Path(req.get('output_root', '')) == root
            and req.get('task_case_id') == case
            and isinstance(original.get('request'), dict)
            and req.get('request') == original['request'])


def unresolved_queue_jobs(runtime, pending_rows, next_case_id):
    """Classify restored local jobs; the following reservation still checks all enrolled roots."""
    c = coordinator(runtime)
    if c is None:
        return [job["job_id"] for job in pending_rows], {}
    bound_case = c.case(next_case_id) if next_case_id else None
    with c.history_snapshot() as (roots, rows):
        receipts = history_receipts(runtime, c, roots)
        claims = {row['job_id']: row for row in rows}
        unresolved = []
        projected = {}
        for job in pending_rows:
            jid = job["job_id"]
            manifest = runtime.output_root / 'job-manifests' / (jid + '.json')
            if job.get('historical') and Path(jid).name == jid:
                if manifest in receipts:
                    continue
                claim = claims.get(job.get('coordination_job_id'))
                if claim and claim.get('released') is True and manifest.is_file():
                    original = manifest.read_bytes()
                    if released_history_for_case(runtime.output_root, job, claim, next_case_id, original, bound_case=bound_case):
                        projected[manifest] = hashlib.sha256(original).hexdigest()
                        continue
            unresolved.append(jid)
        return unresolved, projected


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


def admit_history(runtime, coordinator, roots, jobs, operation_id, *, current_records=None):
    """Validate one coordinated snapshot and return the receipts counted by its budget."""
    receipts = history_receipts(runtime, coordinator, roots)
    legacy = legacy_receipts(runtime, coordinator, roots)
    check_history(roots, jobs, operation_id, receipts, legacy, current_records=current_records)
    return receipts, legacy


def reserve(runtime, operation_id, request, kind, *, projected=None):
    if getattr(runtime, 'require_a04_gate', False):
        raise CoordinationError('A04_SCOPED_ENDPOINT_REQUIRED')
    if runtime.tool_role != 'operator':
        raise CoordinationError('ROLE_FORBIDDEN')
    c = coordinator(runtime, enroll=True)
    if c is None:
        if projected:
            raise CoordinationError('HISTORY_UNRESOLVED: original coordinator required')
        return None
    def admission(roots, jobs):
        receipts, legacy = admit_history(runtime, c, roots, jobs, operation_id)
        for path, digest in (projected or {}).items():
            if path.parent.parent not in roots or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise CoordinationError('HISTORY_UNRESOLVED: projected manifest changed: ' + str(path))
        if kind != 'shared_call':
            budget = runtime.submission_budget(coordinated_jobs=jobs, receipts=receipts, legacy_receipts=legacy)
            if not budget['can_submit']:
                raise CoordinationError('SUBMISSION_BUDGET_EXHAUSTED: '+','.join(budget['block_reasons']))
    return c.reserve(operation_id, request, runtime.runtime_id, kind, check_history=admission)


def recover_reserved_dispatch(runtime):
    """A reserved fenced worker cannot enter native code before launching commits."""
    if runtime.tool_role != 'operator' or runtime.require_a04_gate:
        return
    c = coordinator(runtime)
    if c is None:
        return
    from .queue_owner import owner_exited
    with c.history_snapshot() as (roots, jobs):
        claims = [row for row in jobs if not row['released'] and row['state'] == 'reserved'
                  and row['kind'] == 'shared_job']
    for claim in claims:
        req = claim['request']
        origin = req.get('output_root')
        if not isinstance(origin, str) or not Path(origin).is_absolute():
            continue
        root = Path(origin)
        peer = root != runtime.output_root
        if (root not in roots or not root.is_dir()
                or (peer and (runtime.output_root not in roots or runtime.reconciliation_trust
                              or runtime.legacy_isolated_migration))
                or not owner_exited(req.get('dispatch_owner_v1'))):
            continue
        jid = req.get('native_job_id')
        if not isinstance(jid, str) or Path(jid).name != jid:
            continue
        path = root / 'job-manifests' / (jid + '.json')
        absent = object()
        try:
            original = json.loads(path.read_bytes())
        except FileNotFoundError:
            if peer:
                continue
            original = absent
        if original is not absent and (not isinstance(original, dict)
                or original.get('status') != 'queued' or original.get('job_id') != jid
                or original.get('runtime_id') != claim['owner']
                or original.get('coordination_job_id') != claim['job_id']
                or (original.get('operation_id') or 'job-' + jid) != claim['operation_id']
                or original.get('request') != req.get('request')
                or original.get('task_case_id') != req.get('task_case_id')):
            continue
        try:
            abort_dispatch(c, claim, claim['owner'], 'verified local submitter exit before launching')
        except CoordinationError:
            if not c.get(job_id=claim['job_id'])['released']:
                raise


def abort_dispatch(coordinator, claim, owner, evidence):
    """Only called by the original submitter while worker entry is fenced."""
    if claim is not None:
        coordinator.release(claim['job_id'], owner, {'never_started': True, 'evidence': evidence})


def invoke(runtime, function, *args, claim=None, **kwargs):
    """Reentrant only on the thread currently executing this owned native call."""
    if getattr(runtime, 'require_a04_gate', False):
        return blocked('A04_SCOPED_ENDPOINT_REQUIRED')
    if runtime.tool_role != 'operator':
        return blocked('ROLE_FORBIDDEN')
    context = runtime._native_context
    if getattr(context, 'active', False):
        if claim is not None:
            return blocked('NESTED_SHARED_CLAIM')
        return function(*args, **kwargs)
    try:
        c = coordinator(runtime)
        if c is None:
            if claim is not None:
                return blocked('ORIGINAL_COORDINATOR_REQUIRED')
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
