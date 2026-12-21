#!/usr/bin/env python3
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from find_coverage_blind_tests import (
    SOURCE_CALLS,
    SUBPROCESS_CALLS,
    TEST_ONLY_SOURCE_CALLS,
    find_coverage_blind_tests,
)


def _write(root: Path, files: dict[str, str]) -> list[str]:
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    return [path for path in files if path.startswith("tests/")]


@pytest.mark.parametrize(
    ("source", "reason"),
    [
        (
            "import subprocess\n\ndef test_it():\n    subprocess.run(['python', '-c', 'pass'])\n",
            "runs a subprocess (subprocess.run)",
        ),
        (
            "from subprocess import check_output\n\ndef test_it():\n    check_output(['git'])\n",
            "runs a subprocess (subprocess.check_output)",
        ),
        (
            "import ast\nfrom pathlib import Path\n\ndef test_it():\n"
            "    for f in Path('src').rglob('*.py'):\n        ast.parse(f.read_text())\n",
            "reads source (rglob *.py)",
        ),
        (
            "import inspect\n\ndef test_it():\n    inspect.getsource(test_it)\n",
            "reads source (inspect.getsource)",
        ),
        (
            "from sentry.registry import handler_registry\n\ndef test_it():\n"
            "    for name, handler in handler_registry.registrations.items():\n"
            "        assert handler.schema\n",
            "walks a registry (registrations)",
        ),
        (
            "from sentry.backup.helpers import get_exportable_sentry_models\n\ndef test_it():\n"
            "    assert all(m._meta for m in get_exportable_sentry_models())\n",
            "walks a registry (get_exportable_sentry_models)",
        ),
        (
            "import django.urls\n\ndef test_it():\n"
            "    for view in django.urls.get_resolver().reverse_dict.keys():\n        assert view\n",
            "walks a registry (get_resolver)",
        ),
        (
            "def test_it():\n    assert all(c.scope_map for c in Base.__subclasses__())\n",
            "walks a registry (__subclasses__)",
        ),
    ],
)
def test_flags_test_file(tmp_path: Path, source: str, reason: str) -> None:
    files = _write(tmp_path, {"tests/sentry/test_it.py": source})

    assert reason in find_coverage_blind_tests(files, tmp_path)["tests/sentry/test_it.py"]


@pytest.mark.parametrize(
    ("module", "function"), sorted(SUBPROCESS_CALLS | SOURCE_CALLS | TEST_ONLY_SOURCE_CALLS)
)
@pytest.mark.parametrize("import_form", ["module", "name"])
def test_flags_every_listed_call(
    tmp_path: Path, module: str, function: str, import_form: str
) -> None:
    if import_form == "module":
        source = f"import {module}\n\ndef test_it():\n    {module}.{function}('x')\n"
    else:
        source = f"from {module} import {function}\n\ndef test_it():\n    {function}('x')\n"
    files = _write(tmp_path, {"tests/sentry/test_it.py": source})

    assert "tests/sentry/test_it.py" in find_coverage_blind_tests(files, tmp_path)


def test_flags_subprocess_in_imported_helper(tmp_path: Path) -> None:
    files = _write(
        tmp_path,
        {
            "src/sentry/generate.py": (
                "import subprocess\n\n"
                "def stale_files():\n    return _format('')\n\n"
                "def _format(source):\n    return subprocess.run(['ruff'], input=source).stdout\n"
            ),
            "tests/sentry/test_generate.py": (
                "from sentry.generate import stale_files\n\n"
                "def test_up_to_date():\n    assert not stale_files()\n"
            ),
        },
    )

    assert find_coverage_blind_tests(files, tmp_path) == {
        "tests/sentry/test_generate.py": [
            "runs a subprocess (subprocess.run) via sentry.generate.stale_files"
        ]
    }


def test_ignores_tests_coverage_can_see(tmp_path: Path) -> None:
    files = _write(
        tmp_path,
        {
            "src/sentry/client.py": (
                "import ast\nimport subprocess\n\n"
                "def parse(code):\n    return ast.parse(code)\n\n"
                "def unused():\n    subprocess.run(['git'])\n"
            ),
            "tests/sentry/test_client.py": (
                "from unittest import mock\n\nfrom sentry.client import parse\n\n"
                "@mock.patch('subprocess.run')\n"
                "def test_parse(run):\n    parse('x = 1')\n    handler_registry.register('a')\n"
            ),
        },
    )

    assert find_coverage_blind_tests(files, tmp_path) == {}
