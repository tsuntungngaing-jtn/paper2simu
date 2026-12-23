# Retained-resolution discovery budget

An unusually slow refinement should not block an independently reviewed physical
experiment on a retained coarser mesh. For ordinary COMSOL response discovery
with exhausted implementation controls, the host first checks the usual longest
duration plus reserve. If this does not fit, a physical pivot can use the longest
full observed duration at the retained resolution **and all other identical
implementation controls**, plus the original reserve. Different physical values
at those settings remain in the comparison. The typed physical rebuilder rejects
implementation changes. No new resolution, geometry or solver change is admitted
by this rule.

The original ledger supplies each started and finished timestamp. Missing
resolution metadata, ambiguous timings or unverified matching jobs disable the
shorter estimate. An immutable `trial-cost-*.json` records the contract, ledger
prefix, retained asset, comparable jobs, original estimate, reserve and deadline.
Replay verifies this evidence. A historical decision with no cost receipt uses
its original estimate. Newly prepared experiments still need their own frozen
evidence as described in [response policy](response-policy.md).

The reserve and release checks use the same four-hour clock. A rejected
hypothesis, a newer estimate or a resumed investigation cannot restart it.
