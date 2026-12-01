import unittest

from server.native_expression_readback import inspect_definitions
from server.native_expression_plan import compile_definitions


class Group(dict):
    def varnames(self):
        return list(self)


class Model:
    def tag(self):
        return "Model2"

    def param(self):
        return Group(T="300[K]", extra="5")

    def variable(self, tag):
        if tag != "v1":
            raise KeyError(tag)
        return Group(x="T+1[K]", y="T-1[K]")


class ReadbackTests(unittest.TestCase):
    def test_compile_fixed_setters(self):
        result = compile_definitions({"T":"300[K]"}, {"x":"T+1[K]"}, new_group="v1")
        self.assertEqual(result.splitlines(), ['model.param().set("T", "300[K]");',
                         'model.variable().create("v1");', 'model.variable("v1").set("x", "T+1[K]");'])

    def test_reject_unrepresentable_expression(self):
        with self.assertRaises(ValueError):
            compile_definitions({"T":"300[K]"}, {"x":"a\nb"}, new_group="v1")

    def inspect(self, **overrides):
        args = dict(expected_tag="Model2", parameters={"T": "300[K]"},
                    variable_group_tag="v1", expressions={"x": "T", "z": "T"})
        return inspect_definitions(Model(), **dict(args, **overrides))

    def test_exact_strings_and_set_differences(self):
        result = self.inspect()
        self.assertEqual(result["parameters"]["unexpected"], ["extra"])
        self.assertEqual(result["expressions"], dict(observed={"x": "T+1[K]"},
                         unexpected=["y"], missing=["z"], different=["x"]))

    def test_other_model_or_missing_group(self):
        with self.assertRaises(ValueError):
            self.inspect(expected_tag="Model1")
        with self.assertRaises(KeyError):
            self.inspect(variable_group_tag="other")

    def test_overlap_and_empty_contract(self):
        with self.assertRaises(ValueError):
            self.inspect(expressions={"T":"1"})
        with self.assertRaises(ValueError):
            self.inspect(expressions={})
