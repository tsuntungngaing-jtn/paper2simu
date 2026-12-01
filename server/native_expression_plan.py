"""Compile model definitions to a bounded, offline COMSOL Java method body.

Output is for independent review and later integration in a production writer.
The compiler has no execution entry point, solver connection or file access.
"""
import json
import re


def _identifier(name):
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name):
        raise ValueError("invalid symbol or group name")
    return json.dumps(name)


def _literal(value):
    if not isinstance(value, str) or not value or not value.isascii() or not value.isprintable():
        raise ValueError("expected a printable ASCII model expression")
    return json.dumps(value)


def compile_definitions(parameters, expressions, *, new_group):
    """For a dedicated fresh model; the resource gate must verify its identity."""
    group = _identifier(new_group)
    if not parameters or not expressions or parameters.keys() & expressions.keys():
        raise ValueError("nonempty disjoint global definition sets required")
    lines = [f'model.param().set({_identifier(k)}, {_literal(parameters[k])});'
             for k in sorted(parameters)]
    lines.append(f'model.variable().create({group});')
    for name in sorted(expressions):
        lines.append(f'model.variable({group}).set({_identifier(name)}, {_literal(expressions[name])});')
    return "\n".join(lines) + "\n"
