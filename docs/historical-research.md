# Historical research baselines

This is a provenance note. It contains no launch instructions. Repository objects
were checked separately from the historical receipts. A release identifier alone
cannot identify the bytes imported by a running process.

## 005

The T03 fluid-mesh resume receipt reports Paper2Simu 0.3.2 and a connected
6.4 solver. Its study ID matches a completed manifest with a positive solve
flag. The install receipt identifies [the 0.3.2 source](https://github.com/tsuntungngaing-jtn/paper2simu/commit/d351d6ac3140681b018cb8965b2e0909952ff170).
A pre-reload observation still identified an older runtime. The exact imported
T03 tree and package digest remain unknown. T12 has a separate runtime ID,
a 0.3.2 submission label and its own completed manifest. Its imported revision
is independently unknown. Neither observation is a series-wide version claim.

A stabilization diagnostic changed thermal resistance materially and showed
a temperature undershoot. Preserve the original result, flag numerical
sensitivity, and investigate before adopting a setting. Improved target fit
alone cannot resolve this observation.

## 024

The requested proof22 checkpoint concerns DM08-U24 at step 106 in a custom
optimization experiment. This identification comes from the historical handoff.
Job, launch, loaded modules, revision and package digest are unverified here.
Exclude the separate C1 stationary run and later R34 record. A maintenance
checkout cannot establish execution provenance. Do not infer a generic entry
point or transfer the 005 source attribution.

Track each checkpoint by physical point, objective definition, constraints,
window and step. Retain rejected trials and rationale. A selected checkpoint
is exploratory until independently checked under the same definitions.

## Synthetic regression examples

These examples exercise evidence classification only. No solver values or
acceptance thresholds are inferred.

    >>> def disposition(sensitive, undershoot, closer):
    ...     if sensitive or undershoot:
    ...         return "hold"
    ...     return "review"
    >>> [disposition(True, True, fit) for fit in (False, True)]
    ['hold', 'hold']
    >>> disposition(False, False, True)
    'review'
    >>> def comparable(a, b):
    ...     return len(a) == len(b) == 4 and all(a) and a == b
    >>> point = ("point-a", "objective-a", "constraints-a", "window-a")
    >>> comparable(point, point)
    True
    >>> comparable(point, ("point-b", *point[1:]))
    False
    >>> comparable(point, (*point[:3], ""))
    False
