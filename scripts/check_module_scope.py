"""Offline release diff. Run from the trusted baseline, never from a native worker."""

import argparse
import ast
import hashlib
import json
import sys
import zipfile
from pathlib import Path

# Only leaf implementations may change. Entrypoints, schemas and shared code stay fixed.
MODULES = {
    "coverage": ("science_inputs", ("scan", "coverage")),
    "lookup": ("science_inputs", ("lookup",)),
    "reconstruction": ("science_inputs", ("reconstruct",)),
    "geometry": ("science_inputs", ("topology",)),
    "mapping": ("science_inputs", ("render",)),
    "diagnosis": ("science_review", ("remediation",)),
    "report": ("science_report", ("text", "table", "markdown")),
}
AUX = ("tests/test_{name}_delta.py", "docs/changes/{name}.md")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_package(path):
    with zipfile.ZipFile(path) as archive:
        files = {}
        seen = set()
        for item in archive.namelist():
            prefix, _, key = item.partition("/")
            if (
                prefix != "paper2simu"
                or key.casefold() in seen
                or "\\" in key
                or ":" in key
                or any(x in ("", ".", "..") for x in key.split("/"))
            ):
                raise ValueError("invalid package member " + item)
            seen.add(key.casefold())
            files[key] = archive.read(item)
    meta = json.loads(files.pop("RELEASE_MANIFEST.json"))
    entries = meta.pop("files")
    if len(entries) != len(files) or {e["path"] for e in entries} != set(files):
        raise ValueError("manifest inventory mismatch")
    for entry in entries:
        data = files[entry["path"]]
        if entry["bytes"] != len(data) or entry["sha256"] != sha(data):
            raise ValueError("manifest digest mismatch " + entry["path"])
    return files, {
        k: v for k, v in meta.items() if k not in ("source_commit", "source_binding")
    }


def structure(data, targets):
    tree = ast.parse(data)
    bodies = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in targets:
            if node.name in bodies:
                raise ValueError("duplicate function " + node.name)
            bodies[node.name] = ast.dump(ast.Module(body=node.body, type_ignores=[]))
            node.body = [ast.Pass()]
    if set(bodies) != set(targets):
        raise ValueError("missing module function")
    return ast.dump(tree), bodies


def compare(base, candidate, module):
    source, targets = MODULES[module]
    path = f"server/{source}.py"
    changed = sorted(
        p for p in base.keys() | candidate.keys() if base.get(p) != candidate.get(p)
    )
    allowed = {item.format(name=module) for item in AUX}
    violations = [
        p for p in changed if p != path and (p not in allowed or p not in candidate)
    ]
    functions = []
    if path not in base or path not in candidate:
        violations.append("missing " + path)
    elif path in changed:
        old, a = structure(base[path], targets)
        new, b = structure(candidate[path], targets)
        functions = [name for name in targets if a[name] != b[name]]
        if old != new:
            violations.append(
                "signature, import, constant or sibling changed in " + path
            )
    return {
        "module": module,
        "files": changed,
        "functions": functions,
        "violations": violations,
        "result": "OUT_OF_SCOPE"
        if violations
        else "IN_SCOPE"
        if changed
        else "UNCHANGED",
        "behavior": "NOT_TESTED",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--module", choices=sorted(MODULES), required=True)
    parser.add_argument("--baseline-sha256", required=True)
    args = parser.parse_args(argv)
    try:
        digest = sha(args.baseline.read_bytes())
        if digest != args.baseline_sha256.lower():
            raise ValueError("unexpected baseline SHA256")
        old, before = read_package(args.baseline)
        new, after = read_package(args.candidate)
        if before != after:
            raise ValueError("release metadata changed")
        result = compare(old, new, args.module)
        result.update(baseline=digest, candidate=sha(args.candidate.read_bytes()))
        print(json.dumps(result, indent=2))
        return int(bool(result["violations"]))
    except (
        OSError,
        zipfile.BadZipFile,
        KeyError,
        TypeError,
        ValueError,
        SyntaxError,
    ) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
