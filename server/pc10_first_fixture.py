"""Use the actual local entry instead of the old unbound Gateway callback.

The original PC10-only function accepted an unimplemented external
native_first_fixture_grant. The central first fixture is now the fixed
local-admin route, using the canonical resource and independent audit clock.
"""
from .pc10_native_entry import run_one


def run_fixture(policy, coordinator, history_check, operation):
    if operation.get("mode") not in {"normal", "stop"}:
        raise ValueError("explicit independent fixture operation required")
    return run_one(policy, coordinator, history_check, operation)
