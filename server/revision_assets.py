"""Derive a sibling input without changing the blind build or its execution route."""

import hashlib
import math
import re

from . import local_cases
from .science_workflow import encode

MARKER = re.compile(
    rb"/\*p2s:([A-Za-z_][A-Za-z_0-9.]*)\*/([+-]?(?:\d+\.?\d*|\.\d+)(?:[Ee][+-]?\d+)?)(?![\w.])"
)


def java_recipe(original, initial, point):
    seen = set()

    def substitute(m):
        key = m[1].decode("ascii")
        if key not in initial:
            return m[0]
        if float(m[2]) != initial[key]:
            raise ValueError("recipe literal differs from selected assumption: " + key)
        seen.add(key)
        if point[key] == initial[key]:
            return m[0]
        return m[0][: -len(m[2])] + repr(float(point[key])).encode("ascii")

    revised = MARKER.sub(substitute, original)
    if seen != initial.keys():
        raise ValueError(
            "missing numeric recipe binding: " + str(sorted(initial.keys() - seen))
        )
    return revised


def cases(root, config, bounds, parent):
    result = {}
    for item in config.get("prepared", []):
        point = item["point"]
        if point.keys() != bounds.keys() or any(
            type(point[k]) not in (int, float)
            or not math.isfinite(point[k])
            or not lo <= point[k] <= hi
            for k, (lo, hi) in bounds.items()
        ):
            raise ValueError("invalid Fluent candidate coordinates")
        file = root / item["case"]
        stamp = local_cases.fr._hash(file)
        if (
            file.is_symlink()
            or not file.name.endswith(".cas.h5")
            or stamp != item["sha256"]
            or stamp == parent
            or stamp in result
            or item["parent_sha256"] != parent
            or item["origin"] != "NEW_FROM_PAPER"
            or not item.get("source")
            or any(point == old["point"] for old in result.values())
        ):
            raise ValueError("ambiguous or stale prepared case")
        result[stamp] = item
    return result


def immutable(path, data):
    try:
        with path.open("xb") as f:
            f.write(data)
    except FileExistsError:
        if path.read_bytes() != data:
            raise ValueError("existing candidate differs: " + path.name) from None


def stage(root, plan, doc, initial, point, method, original, pool):
    parent = hashlib.sha256(original).hexdigest()
    if plan["solver"] == "comsol":
        data = java_recipe(original, initial, point)
        stamp = hashlib.sha256(data).hexdigest()
        filename = ".p2s-" + stamp + ".java"
        immutable(root / filename, data)
        child = dict(plan, recipe=filename)
    else:
        stamp, item = next((h, i) for h, i in pool.items() if i["point"] == point)
        child = dict(plan, case=item["case"])
    if stamp == parent:
        raise ValueError("unchanged native input")
    child["case_sha256"] = stamp
    if (
        local_cases.fr._hash(
            root / child["recipe" if plan["solver"] == "comsol" else "case"]
        )
        != stamp
    ):
        raise ValueError("candidate changed")
    reason = doc["revision"]["reason"] + " / " + method + " " + encode(point)
    request = dict(
        doc,
        revision=dict(
            doc["revision"], parent_sha256=parent, input_sha256=stamp, reason=reason
        ),
    )
    prefix = ".p2s-" + hashlib.sha256(encode([child, request]).encode()).hexdigest()
    path = root / (prefix + ".json")
    task = root / (prefix + "-request.json")
    immutable(path, encode(child).encode())
    immutable(task, encode(dict(request, plan=path.name)).encode())
    return path, task, stamp
