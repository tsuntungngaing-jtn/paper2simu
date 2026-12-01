"""Read a scoped model's stored symbolic definitions after an admitted reopen.

The caller owns model selection, reopen verification, and the reviewed expected
definitions. No connector or write method is registered by this module.
"""
from typing import Mapping


def _compare_group(group, expected: Mapping[str, str]):
    names = {str(name) for name in group.varnames()}
    observations = {}
    for name in sorted(names & expected.keys()):
        observations[name] = str(group.get(name))
    return {
        "observed": observations,
        "missing": sorted(expected.keys() - names),
        "unexpected": sorted(names - expected.keys()),
        "different": sorted(name for name, value in observations.items()
                            if value != expected[name]),
    }


def inspect_definitions(java_model, *, expected_tag: str, parameters,
                        variable_group_tag: str, expressions):
    """Compare root parameters and one global Variables group by exact spelling.

    Invoke on an externally identified model. Missing groups and vendor errors
    propagate to the caller. The result covers symbolic text only.
    """
    if not expected_tag or str(java_model.tag()) != expected_tag:
        raise ValueError("native model tag mismatch")
    if not variable_group_tag or not parameters or not expressions:
        raise ValueError("explicit variable group and nonempty definitions required")
    if parameters.keys() & expressions.keys():
        raise ValueError("ambiguous global symbol")
    for group in (parameters, expressions):
        if not all(isinstance(k, str) and k and isinstance(v, str) and v
                   for k, v in group.items()):
            raise ValueError("invalid expected symbol or expression")
    return {
        "model_tag": expected_tag,
        "variable_group_tag": variable_group_tag,
        "parameters": _compare_group(java_model.param(), parameters),
        "expressions": _compare_group(java_model.variable(variable_group_tag), expressions),
    }
