"""Discovery prices are observations, never a change to a release or clock."""

import pytest

from server import trial_budget


def case():
    ns = 10**9
    controls = [dict(key="size", role="resolution"), dict(key="in", role="inlet_form")]
    rows, trials = [], []
    for i, (size, duration) in enumerate([(1, 397), (2, 4126), (1, 481)]):
        rows.append(dict(input_sha256=str(i), started_ns=ns, finished_ns=(duration+1)*ns,
                         state="CLOSED", exit_code=0, active_at_close=0, submissions=1,
                         deadline_ns=14400*ns))
        trials.append(dict(asset=str(i), point={"size":size,"in":0,"k":i},
                           events=dict(reopen="VERIFIED")))
    return dict(controls=controls), dict(best=trials[0], history=trials), rows


def test_short_same_settings_replay(tmp_path):
    ns = 10**9
    doc, out, rows = case()
    args = tmp_path, "contract", doc, out, rows, 60*ns, 4186*ns
    assert trial_budget.select(*args, 1800*ns, True, True) == 4186*ns
    assert trial_budget.select(*args, 1800*ns, False, False) == 4186*ns
    assert trial_budget.select(*args, 541*ns, False, True) == 4186*ns
    assert not list(tmp_path.iterdir())
    assert trial_budget.select(*args, 1800*ns, False, True) == 541*ns
    assert [s["asset"] for s in out["trial_basis"]["samples"]] == ["0","2"]
    assert out["trial_basis"]["deadline_ns"] == rows[0]["deadline_ns"] == 14400*ns
    assert trial_budget.select(*args, 0, True, True) == 541*ns
    rows[-1]["finished_ns"] += 1
    with pytest.raises(ValueError, match="changed comparable"):
        trial_budget.select(*args, 0, True, True)


@pytest.mark.parametrize("field", ["submissions","started_ns","active_at_close","exit_code"])
def test_incomplete_pair_is_not_evidence(field):
    doc, out, rows = case()
    rows[0].pop(field)
    assert trial_budget.comparable(doc, out, rows, 0) is None


def test_resolution_and_reopen_required():
    doc, out, rows = case()
    assert trial_budget.comparable({}, out, rows, 0) is None
    out["history"][2]["point"]["in"] = 1
    assert trial_budget.comparable(doc, out, rows, 0)["estimated_ns"] == 397*10**9
    out["best"]["events"]["reopen"] = "UNKNOWN"
    assert trial_budget.comparable(doc, out, rows, 0) is None
