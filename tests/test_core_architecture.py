"""Architecture contracts for the audited native policy and research subsystem."""
import ast
from pathlib import Path
from unittest import TestCase


MODULES = {
    "pc10_native_entry", "pc10_native_policy", "pc10_policy_contract",
    "pc10_host_primitives", "pc10_enrollment", "pc10_adoption",
    "pc10_research", "pc10_research_plan", "orchestrator",
    "autonomous_exploration", "native_first", "review_authority",
    "acceptance_contract", "controller_tools", "repair", "workflow_state",
    "a04_signed_build", "a04_resource_gate", "historical_evidence",
    "autonomous_a04_review", "ua_native_review", "native_execution_bridge", "ua_case_cycle", "ua_production_host",
    "ua_commissioning_authority", "ua_live_authority", "gateway_integration", "ua_role_service", "ua_host_entry",
}


def imports(path):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level == 1:
                out.update([node.module.split(".")[0]] if node.module else
                           [name.name.split(".")[0] for name in node.names])
            elif node.level == 0 and node.module == "server":
                out.update(name.name.split(".")[0] for name in node.names)
            elif node.level == 0 and (node.module or "").startswith("server."):
                out.add(node.module.split(".")[1])
        elif isinstance(node, ast.Import):
            out.update(name.name.split(".")[1] for name in node.names
                       if name.name.startswith("server."))
    return out & MODULES


class Architecture(TestCase):
    def test_audited_core_has_no_import_cycle_including_lazy_imports(self):
        root = Path(__file__).resolve().parents[1] / "server"
        graph = {name: imports(root / (name + ".py")) for name in MODULES}
        visiting, complete = [], set()
        def visit(name):
            if name in visiting:
                self.fail("Core dependency cycle: " + " -> ".join(visiting + [name]))
            if name in complete:
                return
            visiting.append(name)
            for dependency in sorted(graph[name]):
                visit(dependency)
            visiting.pop()
            complete.add(name)
        for name in sorted(graph):
            visit(name)

    def test_pure_contracts_do_not_import_execution_or_enrollment(self):
        root = Path(__file__).resolve().parents[1] / "server"
        pure = {"pc10_policy_contract", "pc10_research_plan",
                "acceptance_contract", "autonomous_exploration",
                "native_first", "review_authority"}
        for name in pure:
            self.assertLessEqual(imports(root / (name + ".py")), pure, name)

    def test_legacy_public_imports_are_same_implementation(self):
        from server import pc10_native_policy as policy, pc10_policy_contract as contract
        from server import pc10_research, pc10_research_plan
        from server import pc10_host_primitives
        self.assertIs(policy.validate_policy, contract.validate_policy)
        self.assertIs(policy.source_digest, pc10_host_primitives.source_digest)
        self.assertIs(pc10_research.planned_trials, pc10_research_plan.planned_trials)
