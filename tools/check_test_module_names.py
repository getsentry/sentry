"""Fail when two test files would import under the same module name.

pytest's default import mode names a test module after its path from the first
parent directory without an `__init__.py`. Two `test_errors.py` files in such
directories both import as `test_errors`, and any pytest session that collects
both stops with "import file mismatch".
"""

from __future__ import annotations

import posixpath
import subprocess
from collections import defaultdict
from collections.abc import Iterable


def module_name(path: str, files: set[str]) -> str:
    directory, filename = posixpath.split(path)
    parts = [filename.removesuffix(".py")]
    while directory and posixpath.join(directory, "__init__.py") in files:
        directory, package = posixpath.split(directory)
        parts.append(package)
    return ".".join(reversed(parts))


def duplicate_modules(paths: Iterable[str]) -> dict[str, list[str]]:
    files = set(paths)
    modules: dict[str, list[str]] = defaultdict(list)
    for path in sorted(files):
        if posixpath.basename(path).startswith("test_") and path.endswith(".py"):
            modules[module_name(path, files)].append(path)
    return {name: paths for name, paths in modules.items() if len(paths) > 1}


def main() -> int:
    paths = subprocess.run(
        ["git", "ls-files", "--", "tests"], check=True, capture_output=True, text=True
    ).stdout.splitlines()
    duplicates = duplicate_modules(paths)
    for name, files in duplicates.items():
        print(f"Test files import as the same module `{name}`:")
        for path in files:
            print(f"  {path}")
    if duplicates:
        print("Rename one of them, or add an `__init__.py` to its directory.")
    return 1 if duplicates else 0


if __name__ == "__main__":
    raise SystemExit(main())
