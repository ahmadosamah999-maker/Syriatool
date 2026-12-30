"""Code hygiene regression guard: ensures zero duplicate definitions, imports, or string keys."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_no_duplicate_definitions_imports_or_dict_keys_in_src() -> None:
    issues: list[str] = []
    for path in sorted((ROOT / "src").rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)

        seen_funcs: dict[str, int] = {}
        seen_classes: dict[str, int] = {}
        seen_assigns: dict[str, int] = {}
        seen_imports: dict[tuple[str | None, str, str | None], int] = {}

        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name in seen_funcs:
                    issues.append(f"{rel}: duplicate func {node.name} (L{seen_funcs[node.name]} & L{node.lineno})")
                seen_funcs[node.name] = node.lineno
            elif isinstance(node, ast.ClassDef):
                if node.name in seen_classes:
                    issues.append(f"{rel}: duplicate class {node.name} (L{seen_classes[node.name]} & L{node.lineno})")
                seen_classes[node.name] = node.lineno
                seen_methods: dict[str, int] = {}
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        is_setter = any(
                            isinstance(d, ast.Attribute) and d.attr == "setter"
                            for d in item.decorator_list
                        )
                        if not is_setter:
                            if item.name in seen_methods:
                                issues.append(
                                    f"{rel}: duplicate method {node.name}.{item.name} "
                                    f"(L{seen_methods[item.name]} & L{item.lineno})"
                                )
                            seen_methods[item.name] = item.lineno
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        if target.id in seen_assigns:
                            issues.append(
                                f"{rel}: duplicate assign {target.id} (L{seen_assigns[target.id]} & L{node.lineno})"
                            )
                        seen_assigns[target.id] = node.lineno
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    key = (node.module, alias.name, alias.asname)
                    if key in seen_imports:
                        issues.append(
                            f"{rel}: duplicate import {node.module}.{alias.name} "
                            f"(L{seen_imports[key]} & L{node.lineno})"
                        )
                    seen_imports[key] = node.lineno

        for node in ast.walk(tree):
            if isinstance(node, ast.Dict):
                seen_keys: dict[str, int] = {}
                for k in node.keys:
                    if isinstance(k, ast.Constant) and isinstance(k.value, str):
                        if k.value in seen_keys:
                            issues.append(
                                f"{rel}: duplicate dict key {k.value!r} (L{seen_keys[k.value]} & L{k.lineno})"
                            )
                        seen_keys[k.value] = k.lineno

    assert not issues, "Code hygiene violations found:\n" + "\n".join(issues)
