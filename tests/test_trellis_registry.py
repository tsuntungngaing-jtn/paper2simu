"""Offline development registry integrity regressions."""
from pathlib import Path
import importlib.util
import json
import unittest


HERE = Path(__file__).resolve().parents[1] / "docs" / "trellis"
SPEC = importlib.util.spec_from_file_location("check_registry", HERE / "check_registry.py")
registry = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(registry)


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((HERE / "registry.json").read_bytes())

    def test_actual_references(self):
        self.assertEqual(registry.validate(self.data), len(registry.entries(self.data)))

    def test_duplicate(self):
        self.data["records"].append(self.data["records"][0].copy())
        with self.assertRaisesRegex(ValueError, "duplicate"):
            registry.validate(self.data)

    def test_missing_reference(self):
        self.data["routes"][0]["via"].append("ST-999")
        with self.assertRaisesRegex(ValueError, "unresolved"):
            registry.validate(self.data)

    def test_cycle(self):
        row = next(r for r in self.data["records"] if r["id"] == "DT-001")
        row["depends_on"] = ["DT-002"]
        with self.assertRaisesRegex(ValueError, "cycle"):
            registry.validate(self.data)

    def test_invalid_dependency_type(self):
        self.data["records"][0]["depends_on"] = ["RT-001"]
        with self.assertRaisesRegex(ValueError, "dependency type"):
            registry.validate(self.data)

    def test_reassignment(self):
        prior = json.loads((HERE / "registry.json").read_bytes())
        self.data["stations"][0]["name"] = "New function"
        with self.assertRaisesRegex(ValueError, "reassigned"):
            registry.validate(self.data, prior)

    def test_rebinding_private_artifact(self):
        prior = json.loads((HERE / "registry.json").read_bytes())
        row = next(r for r in self.data["records"] if r["id"].startswith("ART-"))
        row["binding"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "reassigned"):
            registry.validate(self.data, prior)
