"""Pure scientific acceptance schema; no controller or native authority."""
import math
from .contracts import aggregate

LAYER_ORDER = ('api', 'geometry', 'selection', 'physics', 'numerical', 'scientific', 'reopen')


def validate_acceptance(spec):
    if spec is None:
        return
    if not isinstance(spec, dict) or not isinstance(spec.get('criteria'), list) or not spec['criteria']:
        raise ValueError('acceptance_spec requires nonempty criteria')
    required = spec.get('required_checks', [])
    if not isinstance(required, list) or any(name not in LAYER_ORDER for name in required):
        raise ValueError('required_checks must name supported validation layers')
    ids = set()
    for criterion in spec['criteria']:
        if not isinstance(criterion, dict) or not isinstance(criterion.get('id'), str) or not criterion['id'] or criterion['id'] in ids:
            raise ValueError('Criteria require unique IDs')
        ids.add(criterion['id'])
        if criterion.get('metric') not in ('relative_error', 'absolute_error'):
            raise ValueError('Explicit relative_error or absolute_error metric required')
        for key in ('reference', 'tolerance'):
            value = criterion.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError('Finite reference and tolerance required')
        if criterion['tolerance'] < 0 or (criterion['metric'] == 'relative_error' and criterion['reference'] == 0):
            raise ValueError('Invalid tolerance or zero relative-error reference')
        if not isinstance(criterion.get('unit'), str) or not criterion['unit'].strip():
            raise ValueError('Explicit unit required; use 1 for dimensionless values')


def compare_observations(contract, observations, execution_status):
    """Same strict per-item numeric comparison for current and archived runs.

    No state mutation or authority, no upgrade to final scientific PASS.
    """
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
    if execution_status not in ('PASS', 'COMPLETED', 'SUCCESS'):
        status = 'BLOCKED'
    return checks, status
