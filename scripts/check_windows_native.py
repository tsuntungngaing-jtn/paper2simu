"""Require every native integration scenario, including parameter variants."""
import sys
from xml.etree import ElementTree

REQUIRED = {
    'test_first_fluent252',
    'test_fyp_managed[first]',
    'test_worker[25.2]',
    'test_setup[25.2-0.40.1-relaxation_factor]',
    'test_autonomous[True-25.2]',
    'test_stop_receipt[25.2-2-124-True]',
    'test_stop_receipt[25.2-3-124-False]',
    'test_stop_receipt[25.2-2-0-False]',
    'test_fyp_managed[False]',
    'test_fyp_managed[True]',
    'test_fyp_managed[reverted]',
    'test_fyp_managed[lost]',
    'test_fyp_managed[lost_pid]',
    'test_loop[archive]',
    'test_autonomous[False-24.2]',
    'test_autonomous[True-23.1.0]',
    'test_autonomous[True-23.1]',
    'test_autonomous[True-24.2]',
    'test_guard_hung_owner',
    'test_java_offline_pair',
    'test_loop[False]',
    'test_loop[True]',
    'test_loop[close]',
    'test_loop[closed_after_release]',
    'test_loop[explicit]',
    'test_loop[reboot]',
    'test_no_fit[ALTERNATIVE]',
    'test_no_fit[CHECK_MEASUREMENT]',
    'test_no_fit[HOLD]',
    'test_no_fit[missing]',
    'test_old_revision',
    'test_owner_disconnect',
    'test_paired_review_and_signed_execution',
    'test_setup[23.1-0.37.0-under_relaxation]',
    'test_setup[23.1.0-0.37.0-under_relaxation]',
    'test_setup[24.2-0.43.0-relaxation_factor]',
    'test_stop_receipt[23.1-2-0-False]',
    'test_stop_receipt[23.1-2-124-True]',
    'test_stop_receipt[23.1-3-124-False]',
    'test_stop_receipt[24.2-2-0-False]',
    'test_stop_receipt[24.2-2-124-True]',
    'test_stop_receipt[24.2-3-124-False]',
    'test_worker[23.1.0]',
    'test_worker[23.1]',
    'test_worker[24.2]',
    'test_workflow',
    'test_workflow_signed_resolution',
}

if __name__ == "__main__":
    cases = ElementTree.parse(sys.argv[1]).iter("testcase")
    passed = {c.attrib["name"] for c in cases
              if not any(c.find(tag) is not None for tag in ("skipped", "failure", "error"))}
    if REQUIRED - passed:
        raise SystemExit(f"Missing successful native cases: {sorted(REQUIRED - passed)}")
    print(f"Verified all {len(REQUIRED)} required Windows scenarios")
