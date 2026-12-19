#----------------------------------------------------------------------
# 의존 규칙 시험 — 블록 구조가 무너지지 않게 (plan 3장)
#----------------------------------------------------------------------
import ast
import os

PACKAGES_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "packages")

# 패키지마다 import 해도 되는 우리 패키지
ALLOWED = {"da_core": set(), "da_adapters": {"da_core"}, "da_index": {"da_core"}, "da_retrieve": {"da_core"},
           "da_agent": {"da_core"}}


def _imports_by_package()->dict:
    found:dict = {}
    for package in sorted(os.listdir(PACKAGES_DIR)):
        names:set = set()
        for folder, _, files in os.walk(os.path.join(PACKAGES_DIR, package, package)):
            for file_name in files:
                if not file_name.endswith(".py"):
                    continue
                with open(os.path.join(folder, file_name), encoding="utf-8") as f:
                    tree = ast.parse(f.read())
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        names.update(alias.name.split(".")[0] for alias in node.names)
                    if isinstance(node, ast.ImportFrom) and node.level == 0:
                        names.add(node.module.split(".")[0])
        found[package] = names
    return found


def test_import_rules():
    for package, names in _imports_by_package().items():
        assert not any(name.startswith("arag") for name in names), package       # AgenticRAG 코드를 쓰지 않음
        if package != "da_agent":
            assert "deepagents" not in names, package
        # [bong][2026-12-19] 커넥터와는 코드를 나누지 않고 약속으로만 만남 (DA-007 FR-001)
        assert not any("connector" in name for name in names), package
        if package == "da_app":
            continue                                                            # 조립기는 모두 import 해도 됨
        ours = set(name for name in names if name.startswith("da_")) - {package}
        assert ours <= ALLOWED.get(package, {"da_core"}), package
