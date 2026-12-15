"""Print lines, fan-in and fan-out per module, and every import that breaks the layer order."""

import ast
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("replenishment", "forecast_service")
# A package may import only from packages listed for it.
ALLOWED = {
    "domain": set(),
    "rules": {"domain"},
    "config": {"domain", "rules"},
    "data": {"domain"},
    "ai": {"domain", "config", "data"},
    "services": {"domain", "rules", "data", "ai", "config"},
}


def name_of(path: Path) -> str:
    return ".".join(path.relative_to(ROOT).with_suffix("").parts)


def imports(path: Path) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module:
            found |= {node.module, *(f"{node.module}.{alias.name}" for alias in node.names)}
        elif isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
    return found


def main() -> None:
    files = [f for p in PACKAGES for f in (ROOT / p).rglob("*.py") if f.name != "__init__.py"]
    modules = {name_of(f): f for f in files}
    uses = {m: (imports(f) & modules.keys()) - {m} for m, f in modules.items()}
    used_by = defaultdict(set)
    for module, targets in uses.items():
        for target in targets:
            used_by[target].add(module)
    print(f"{'module':46}{'lines':>6}{'fan-in':>8}{'fan-out':>9}")
    for module, path in sorted(modules.items()):
        lines = len(path.read_text(encoding="utf-8").splitlines())
        print(f"{module:46}{lines:6}{len(used_by[module]):8}{len(uses[module]):9}")
    broken = [
        f"{module} -> {target}"
        for module, targets in uses.items()
        for target in targets
        if (layer := module.split(".")[1]) in ALLOWED
        and target.split(".")[1] not in ALLOWED[layer] | {layer}
    ]
    crossing = [f"{m} -> {t}" for m, ts in uses.items() for t in ts if m[:5] != t[:5]]
    print(f"\nImports against the layer order: {broken or 'none'}")
    print(f"Imports between OpenBoxes side and Forecast Service: {crossing or 'none'}")


if __name__ == "__main__":
    main()
