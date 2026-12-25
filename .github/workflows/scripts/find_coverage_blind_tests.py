#!/usr/bin/env python3
"""Find tests whose results per-test coverage can't link to the source they depend on.

Per-test coverage only records lines that run while a test runs. Some tests
depend on code that never runs under their coverage context:

- they start a subprocess, which coverage doesn't trace,
- they read source as text, with ast, inspect.getsource or a glob over *.py files,
- they walk a registry, URL conf or class hierarchy that modules fill at import time,
  before any test's coverage context starts.

Selective testing can't select these tests for a source change, so it runs
them on every PR. This finds them with a static scan of the test files, plus
the sentry and tools functions they import (following calls within the
function's module), since a test can reach a subprocess through a helper.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING

SUBPROCESS_CALLS = frozenset(
    {
        ("subprocess", "run"),
        ("subprocess", "Popen"),
        ("subprocess", "call"),
        ("subprocess", "check_call"),
        ("subprocess", "check_output"),
        ("subprocess", "getoutput"),
        ("subprocess", "getstatusoutput"),
        ("os", "system"),
        ("os", "popen"),
        ("asyncio", "create_subprocess_exec"),
        ("asyncio", "create_subprocess_shell"),
    }
)
SOURCE_CALLS = frozenset(
    {
        ("inspect", "getsource"),
        ("inspect", "getsourcelines"),
        ("inspect", "getsourcefile"),
        ("pkgutil", "walk_packages"),
    }
)
# Only in the test file itself: helpers call ast.parse on strings, and
# iter_modules on arbitrary directories, too often to count there.
TEST_ONLY_SOURCE_CALLS = frozenset({("ast", "parse"), ("pkgutil", "iter_modules")})
REGISTRY_WALK_CALLS = frozenset({"__subclasses__", "get_models", "get_exportable_sentry_models"})
REGISTRY_NAME = re.compile(r"registr|get_resolver|url_patterns")

# Files without any of these can't match, so they're skipped without parsing.
HELPER_HINTS = re.compile(
    r"subprocess|os\.system|os\.popen|from os import|getsource|walk_packages|glob\("
)
TEST_HINTS = re.compile(
    "|".join(
        (
            HELPER_HINTS.pattern,
            r"iter_modules|ast\.parse|from ast import",
            *REGISTRY_WALK_CALLS,
            REGISTRY_NAME.pattern,
        )
    )
)
FROM_IMPORT = re.compile(r"^\s*from\s+((?:sentry|tools)(?:\.\w+)+)\s+import\b", re.MULTILINE)

if TYPE_CHECKING:
    # Only for annotations, so the module still imports on Python 3.9.
    Imports = dict[str, tuple[str, str | None]]


def _imports(nodes: Iterable[ast.AST]) -> Imports:
    """Local name -> (module, attribute), with attribute None for module imports."""
    names: Imports = {}
    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    names[alias.asname] = (alias.name, None)
                else:
                    top = alias.name.split(".")[0]
                    names[top] = (top, None)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            for alias in node.names:
                names[alias.asname or alias.name] = (node.module, alias.name)
    return names


def _call_target(func: ast.expr, imports: Imports) -> tuple[str, str] | None:
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        module, attr = imports.get(func.value.id, ("", ""))
        if attr is None:
            return module, func.attr
    elif isinstance(func, ast.Name):
        module, attr = imports.get(func.id, ("", None))
        if attr is not None:
            return module, attr
    return None


def _names(node: ast.AST) -> Iterator[str]:
    for child in ast.walk(node):
        if isinstance(child, ast.Name):
            yield child.id
        elif isinstance(child, ast.Attribute):
            yield child.attr


def _reasons(nodes: Iterable[ast.AST], imports: Imports, in_test: bool) -> set[str]:
    """Why these nodes (every node of a test file or of helper functions) are coverage-blind."""
    source_calls = SOURCE_CALLS | TEST_ONLY_SOURCE_CALLS if in_test else SOURCE_CALLS
    reasons: set[str] = set()
    for node in nodes:
        if isinstance(node, ast.Call):
            target = _call_target(node.func, imports)
            if target in SUBPROCESS_CALLS:
                reasons.add(f"runs a subprocess ({'.'.join(target)})")
            elif target in source_calls:
                reasons.add(f"reads source ({'.'.join(target)})")
            elif isinstance(node.func, ast.Attribute):
                attr = node.func.attr
                if attr in ("glob", "rglob") and any(
                    isinstance(arg, ast.Constant)
                    and isinstance(arg.value, str)
                    and arg.value.endswith(".py")
                    for arg in node.args
                ):
                    reasons.add(f"reads source ({attr} *.py)")
                elif in_test and attr in REGISTRY_WALK_CALLS:
                    reasons.add(f"walks a registry ({attr})")
            elif (
                in_test and isinstance(node.func, ast.Name) and node.func.id in REGISTRY_WALK_CALLS
            ):
                reasons.add(f"walks a registry ({node.func.id})")
        elif in_test and isinstance(node, (ast.For, ast.comprehension)):
            name = next((n for n in _names(node.iter) if REGISTRY_NAME.search(n)), None)
            if name:
                reasons.add(f"walks a registry ({name})")
    return reasons


class _Helpers:
    def __init__(self, repo_root: Path) -> None:
        self.repo_root = repo_root
        self._modules: dict[str, tuple[Imports, dict[str, ast.AST]] | None] = {}
        self._hints: dict[str, bool] = {}

    def _path(self, module: str) -> Path | None:
        rel = module.replace(".", "/")
        for base in (self.repo_root / "src", self.repo_root):
            for path in (base / f"{rel}.py", base / rel / "__init__.py"):
                if path.is_file():
                    return path
        return None

    def might_match(self, module: str) -> bool:
        if module not in self._hints:
            path = self._path(module)
            self._hints[module] = path is not None and bool(
                HELPER_HINTS.search(path.read_text(errors="ignore"))
            )
        return self._hints[module]

    def _module(self, module: str) -> tuple[Imports, dict[str, ast.AST]] | None:
        if module not in self._modules:
            parsed = None
            path = self._path(module)
            if path is not None:
                try:
                    tree = ast.parse(path.read_text(errors="ignore"))
                except SyntaxError:
                    tree = None
                if tree is not None:
                    functions: dict[str, ast.AST] = {
                        node.name: node
                        for node in tree.body
                        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    }
                    parsed = (_imports(ast.walk(tree)), functions)
            self._modules[module] = parsed
        return self._modules[module]

    def reasons(self, module: str, name: str) -> set[str]:
        parsed = self._module(module)
        if parsed is None:
            return set()
        imports, functions = parsed
        seen: set[str] = set()
        todo = [name]
        while todo:
            fn = todo.pop()
            if fn in seen or fn not in functions:
                continue
            seen.add(fn)
            todo.extend(n for n in _names(functions[fn]) if n in functions)
        nodes = (node for fn in seen for node in ast.walk(functions[fn]))
        found = _reasons(nodes, imports, in_test=False)
        return {f"{reason} via {module}.{name}" for reason in found}


def find_coverage_blind_tests(test_files: Iterable[str], repo_root: Path) -> dict[str, list[str]]:
    """Map each coverage-blind test file (repo-relative) to why it was flagged."""
    helpers = _Helpers(repo_root)
    flagged: dict[str, list[str]] = {}
    for rel in test_files:
        try:
            text = (repo_root / rel).read_text(errors="ignore")
        except OSError:
            continue
        helper_modules = {m for m in FROM_IMPORT.findall(text) if helpers.might_match(m)}
        if not helper_modules and not TEST_HINTS.search(text):
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        nodes = list(ast.walk(tree))
        imports = _imports(nodes)
        reasons = _reasons(nodes, imports, in_test=True)
        if helper_modules:
            used = {node.id for node in nodes if isinstance(node, ast.Name)}
            for local, (module, attr) in imports.items():
                if attr is not None and module in helper_modules and local in used:
                    reasons |= helpers.reasons(module, attr)
        if reasons:
            flagged[rel] = sorted(reasons)
    return flagged
