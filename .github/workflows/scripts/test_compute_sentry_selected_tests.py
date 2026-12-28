#!/usr/bin/env python3
"""Tests for compute-sentry-selected-tests.py."""

from __future__ import annotations

import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

# Import the dash-named script as a module
_script_path = Path(__file__).parent / "compute-sentry-selected-tests.py"
_spec = importlib.util.spec_from_file_location("compute_sentry_selected_tests", _script_path)
_mod = importlib.util.module_from_spec(_spec)
sys.modules["compute_sentry_selected_tests"] = _mod
_spec.loader.exec_module(_mod)

from compute_sentry_selected_tests import (
    ALWAYS_RUN_TESTS,
    EXTRA_DIR_TO_TEST_MAPPING,
    EXTRA_FILE_TO_TEST_MAPPING,
    FEATURE_ENUMERATION_TESTS,
    FULL_SUITE_TRIGGERS,
    PUBLIC_API_MATRIX_TEST,
    _changed_files_match_public_api_matrix_paths,
    _coverage_blind_tests,
    _query_coverage,
    _query_test_counts,
    main,
)

# Repo root — used to resolve config paths, which are all repo-relative.
_REPO_ROOT = Path(__file__).parents[3]


def _stale_msg(path: str, kind: str = "file") -> str:
    return (
        f"{path!r} no longer exists on disk.\n"
        f"  If this {kind} was renamed, update this path in the selective testing config.\n"
        f"  If it was deleted, remove this entry from the config too."
    )


def _create_coverage_db(path: str, file_to_contexts: dict[str, list[str]]) -> None:
    """Create a minimal coverage DB mapping source files to test contexts."""
    conn = sqlite3.connect(path)
    cur = conn.cursor()
    cur.execute("CREATE TABLE file (id INTEGER PRIMARY KEY, path TEXT)")
    cur.execute("CREATE TABLE context (id INTEGER PRIMARY KEY, context TEXT)")
    cur.execute("CREATE TABLE line_bits (file_id INTEGER, context_id INTEGER, numbits BLOB)")

    file_id = 0
    ctx_id = 0
    for file_path, contexts in file_to_contexts.items():
        file_id += 1
        cur.execute("INSERT INTO file VALUES (?, ?)", (file_id, file_path))
        for ctx in contexts:
            ctx_id += 1
            cur.execute("INSERT INTO context VALUES (?, ?)", (ctx_id, ctx))
            cur.execute("INSERT INTO line_bits VALUES (?, ?, ?)", (file_id, ctx_id, b"\x01"))

    conn.commit()
    conn.close()


def _run(args: list[str], env: dict[str, str] | None = None):
    with mock.patch("sys.argv", ["compute-sentry-selected-tests"] + args):
        if env:
            with mock.patch.dict(os.environ, env):
                return main()
        return main()


class TestQueryCoverage:
    def test_sentry_source_maps_to_sentry_tests(self, tmp_path):
        db = str(tmp_path / "coverage.db")
        _create_coverage_db(
            db,
            {
                "../sentry/src/sentry/models/organization.py": [
                    "../sentry/tests/sentry/api/test_organization.py::TestOrg::test_get|run",
                ],
            },
        )
        assert _query_coverage(db, ["../sentry/src/sentry/models/organization.py"]) == {
            "tests/sentry/api/test_organization.py"
        }

    def test_getsentry_tests_excluded(self, tmp_path):
        """Coverage contexts pointing to getsentry tests should be dropped."""
        db = str(tmp_path / "coverage.db")
        _create_coverage_db(
            db,
            {
                "../sentry/src/sentry/models/organization.py": [
                    "tests/getsentry/test_features.py::TestFeatures::test_org|run",
                ],
            },
        )
        assert _query_coverage(db, ["../sentry/src/sentry/models/organization.py"]) == set()

    def test_missing_tables_raises(self, tmp_path):
        db = str(tmp_path / "coverage.db")
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE dummy (id INTEGER)")
        conn.close()
        with pytest.raises(ValueError, match="missing line_bits/context"):
            _query_coverage(db, ["foo.py"])

    def test_zero_bits_excluded(self, tmp_path):
        db = str(tmp_path / "coverage.db")
        conn = sqlite3.connect(db)
        cur = conn.cursor()
        cur.execute("CREATE TABLE file (id INTEGER PRIMARY KEY, path TEXT)")
        cur.execute("CREATE TABLE context (id INTEGER PRIMARY KEY, context TEXT)")
        cur.execute("CREATE TABLE line_bits (file_id INTEGER, context_id INTEGER, numbits BLOB)")
        cur.execute("INSERT INTO file VALUES (1, '../sentry/src/sentry/foo.py')")
        cur.execute(
            "INSERT INTO context VALUES (1, '../sentry/tests/sentry/test_foo.py::T::test|run')"
        )
        cur.execute("INSERT INTO line_bits VALUES (1, 1, ?)", (b"\x00\x00",))
        conn.commit()
        conn.close()
        assert _query_coverage(db, ["../sentry/src/sentry/foo.py"]) == set()


class TestQueryTestCounts:
    def test_counts_distinct_test_ids_per_file(self, tmp_path):
        db_path = tmp_path / "coverage.db"
        _create_coverage_db(
            str(db_path),
            {
                "../sentry/src/sentry/a.py": [
                    "../sentry/tests/sentry/test_a.py::T::test_one|setup",
                    "../sentry/tests/sentry/test_a.py::T::test_one|run",
                    "../sentry/tests/sentry/test_a.py::T::test_one|teardown",
                    "../sentry/tests/sentry/test_a.py::T::test_gen_000|run",
                    "../sentry/tests/sentry/test_a.py::T::test_gen_001|run",
                    "../sentry/tests/sentry/test_b.py::test_x[1]|run",
                ],
                "../sentry/src/sentry/b.py": [
                    "../sentry/tests/sentry/test_b.py::test_x[1]|run",
                    "../sentry/tests/sentry/test_b.py::test_x[2]|run",
                    "../sentry/tests/sentry/test_c.py::test_y|run",
                    "tests/getsentry/test_a.py::test_z|run",
                ],
            },
        )
        counts = _query_test_counts(
            str(db_path),
            ["tests/sentry/test_a.py", "tests/sentry/test_b.py", "tests/sentry/test_new.py"],
        )
        assert counts == {"tests/sentry/test_a.py": 3, "tests/sentry/test_b.py": 2}


class TestMain:
    @pytest.fixture(autouse=True)
    def _patch_find_test_imports(self):
        with (
            mock.patch("compute_sentry_selected_tests.find_test_imports", return_value=set()),
            mock.patch("compute_sentry_selected_tests._coverage_blind_tests", return_value={}),
        ):
            yield

    def test_no_changed_files_falls_back_to_full_suite(self, tmp_path):
        db_path = tmp_path / "coverage.db"
        _create_coverage_db(str(db_path), {})
        gh_output = tmp_path / "gh_output"
        gh_output.write_text("")

        _run(
            ["--coverage-db", str(db_path), "--changed-files", "", "--github-output"],
            {"GITHUB_OUTPUT": str(gh_output)},
        )
        assert "has-selected-tests=false" in gh_output.read_text()

    def test_full_suite_trigger(self, tmp_path):
        db_path = tmp_path / "coverage.db"
        _create_coverage_db(str(db_path), {})
        gh_output = tmp_path / "gh_output"
        gh_output.write_text("")

        _run(
            ["--coverage-db", str(db_path), "--changed-files", "pyproject.toml", "--github-output"],
            {"GITHUB_OUTPUT": str(gh_output)},
        )
        assert "has-selected-tests=false" in gh_output.read_text()

    def test_migration_triggers_full_suite(self, tmp_path):
        db_path = tmp_path / "coverage.db"
        _create_coverage_db(str(db_path), {})
        gh_output = tmp_path / "gh_output"
        gh_output.write_text("")

        _run(
            [
                "--coverage-db",
                str(db_path),
                "--changed-files",
                "src/sentry/migrations/0042_add_field.py",
                "--github-output",
            ],
            {"GITHUB_OUTPUT": str(gh_output)},
        )
        assert "has-selected-tests=false" in gh_output.read_text()

    def test_selective_returns_matched_tests(self, tmp_path):
        db_path = tmp_path / "coverage.db"
        _create_coverage_db(
            str(db_path),
            {
                "../sentry/src/sentry/models/org.py": [
                    "../sentry/tests/sentry/test_org.py::T::test|run",
                ],
            },
        )
        output = tmp_path / "output.txt"
        gh_output = tmp_path / "gh_output"
        gh_output.write_text("")

        with mock.patch("compute_sentry_selected_tests.Path.exists", return_value=True):
            _run(
                [
                    "--coverage-db",
                    str(db_path),
                    "--changed-files",
                    "src/sentry/models/org.py",
                    "--output",
                    str(output),
                    "--github-output",
                ],
                {"GITHUB_OUTPUT": str(gh_output)},
            )

        gh = gh_output.read_text()
        assert "has-selected-tests=true" in gh
        assert f"test-count={1 + len(ALWAYS_RUN_TESTS)}" in gh
        expected_output = sorted({"tests/sentry/test_org.py"} | ALWAYS_RUN_TESTS)
        assert output.read_text().splitlines() == expected_output

    def test_writes_test_item_count(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        db_path = tmp_path / "coverage.db"
        _create_coverage_db(
            str(db_path),
            {
                "../sentry/src/sentry/models/org.py": [
                    "../sentry/tests/sentry/test_org.py::T::test_a|run",
                    "../sentry/tests/sentry/test_org.py::T::test_b|run",
                ],
            },
        )
        github_output = tmp_path / "github_output"

        with mock.patch("compute_sentry_selected_tests.Path.exists", return_value=True):
            _run(
                [
                    "--coverage-db",
                    str(db_path),
                    "--changed-files",
                    "src/sentry/models/org.py",
                    "--output",
                    str(tmp_path / "output.txt"),
                    "--github-output",
                ],
                {"GITHUB_OUTPUT": str(github_output)},
            )

        assert "test-item-count=2\n" in github_output.read_text()
        assert f"test-count={1 + len(ALWAYS_RUN_TESTS)}\n" in github_output.read_text()
        counts = json.loads((tmp_path / "output.counts.json").read_text())
        assert counts["tests/sentry/test_org.py"] == 2
        assert sorted(counts) == sorted({"tests/sentry/test_org.py"} | ALWAYS_RUN_TESTS)

    @pytest.mark.parametrize("coverage_available", [True, False])
    def test_item_count_uses_per_file_maximum_and_new_files(
        self, tmp_path, monkeypatch, coverage_available
    ):
        monkeypatch.chdir(tmp_path)
        tests_dir = tmp_path / "tests/sentry"
        tests_dir.mkdir(parents=True)
        (tests_dir / "test_a.py").write_text("def test_one(): pass\ndef test_two(): pass\n")
        (tests_dir / "test_b.py").write_text("def test_three(): pass\n")
        (tests_dir / "test_new.py").write_text("def test_four(): pass\n")
        db_path = tmp_path / "coverage.db"
        _create_coverage_db(
            str(db_path),
            {
                "../sentry/src/sentry/a.py": [
                    "../sentry/tests/sentry/test_a.py::test_one|run",
                    *[
                        f"../sentry/tests/sentry/test_b.py::test_generated_{i}|run"
                        for i in range(500)
                    ],
                ],
            },
        )
        if not coverage_available:
            monkeypatch.setattr(
                "compute_sentry_selected_tests._query_test_counts",
                mock.Mock(side_effect=sqlite3.OperationalError("unavailable")),
            )
        github_output = tmp_path / "github_output"
        assert (
            _run(
                [
                    "--coverage-db",
                    str(db_path),
                    "--changed-files",
                    "src/sentry/a.py tests/sentry/test_new.py",
                    "--github-output",
                ],
                {"GITHUB_OUTPUT": str(github_output)},
            )
            == 0
        )

        assert "test-count=3\n" in github_output.read_text()
        expected_count = 503 if coverage_available else 4
        assert f"test-item-count={expected_count}\n" in github_output.read_text()

    def test_getsentry_tests_filtered_out(self, tmp_path):
        """Coverage may return getsentry tests — they should be filtered."""
        db_path = tmp_path / "coverage.db"
        _create_coverage_db(
            str(db_path),
            {
                "../sentry/src/sentry/models/org.py": [
                    "../sentry/tests/sentry/test_org.py::T::test|run",
                    "tests/getsentry/test_features.py::T::test|run",
                ],
            },
        )
        output = tmp_path / "output.txt"
        gh_output = tmp_path / "gh_output"
        gh_output.write_text("")

        with mock.patch("compute_sentry_selected_tests.Path.exists", return_value=True):
            _run(
                [
                    "--coverage-db",
                    str(db_path),
                    "--changed-files",
                    "src/sentry/models/org.py",
                    "--output",
                    str(output),
                    "--github-output",
                ],
                {"GITHUB_OUTPUT": str(gh_output)},
            )

        assert f"test-count={1 + len(ALWAYS_RUN_TESTS)}" in gh_output.read_text()
        expected_output = sorted({"tests/sentry/test_org.py"} | ALWAYS_RUN_TESTS)
        assert output.read_text().splitlines() == expected_output

    def test_changed_test_file_included(self, tmp_path):
        db_path = tmp_path / "coverage.db"
        _create_coverage_db(str(db_path), {})
        gh_output = tmp_path / "gh_output"
        gh_output.write_text("")

        with mock.patch("compute_sentry_selected_tests.Path.exists", return_value=True):
            _run(
                [
                    "--coverage-db",
                    str(db_path),
                    "--changed-files",
                    "tests/sentry/test_new.py",
                    "--output",
                    f"{tmp_path}/output.txt",
                    "--github-output",
                ],
                {"GITHUB_OUTPUT": str(gh_output)},
            )

        gh = gh_output.read_text()
        assert "has-selected-tests=true" in gh
        assert f"test-count={1 + len(ALWAYS_RUN_TESTS)}" in gh

    def test_excluded_test_dirs_skipped(self, tmp_path):
        """Tests in acceptance/apidocs/js/tools should not be selected."""
        db_path = tmp_path / "coverage.db"
        _create_coverage_db(str(db_path), {})
        gh_output = tmp_path / "gh_output"
        gh_output.write_text("")

        with mock.patch("compute_sentry_selected_tests.Path.exists", return_value=True):
            _run(
                [
                    "--coverage-db",
                    str(db_path),
                    "--changed-files",
                    "tests/acceptance/test_foo.py tests/js/test_bar.py",
                    "--github-output",
                ],
                {"GITHUB_OUTPUT": str(gh_output)},
            )

        assert f"test-count={len(ALWAYS_RUN_TESTS)}" in gh_output.read_text()

    def test_zero_coverage_matches_still_runs_always_run_tests(self, tmp_path):
        """No coverage matches should still run ALWAYS_RUN_TESTS, not the full suite."""
        db_path = tmp_path / "coverage.db"
        _create_coverage_db(str(db_path), {})
        output = tmp_path / "output.txt"
        gh_output = tmp_path / "gh_output"
        gh_output.write_text("")

        _run(
            [
                "--coverage-db",
                str(db_path),
                "--changed-files",
                "src/sentry/some_new_file.py",
                "--output",
                str(output),
                "--github-output",
            ],
            {"GITHUB_OUTPUT": str(gh_output)},
        )

        gh = gh_output.read_text()
        assert "has-selected-tests=true" in gh
        assert f"test-count={len(ALWAYS_RUN_TESTS)}" in gh
        assert set(output.read_text().splitlines()) == ALWAYS_RUN_TESTS

    def test_renamed_file_queries_old_path(self, tmp_path):
        """When a file is renamed, the old path should be queried against the coverage DB."""
        db_path = tmp_path / "coverage.db"
        _create_coverage_db(
            str(db_path),
            {
                # Coverage DB still has the old filename
                "../sentry/src/sentry/models/old_name.py": [
                    "../sentry/tests/sentry/test_old_name.py::T::test|run",
                ],
            },
        )
        output = tmp_path / "output.txt"
        gh_output = tmp_path / "gh_output"
        gh_output.write_text("")

        with mock.patch("compute_sentry_selected_tests.Path.exists", return_value=True):
            _run(
                [
                    "--coverage-db",
                    str(db_path),
                    "--changed-files",
                    "src/sentry/models/new_name.py",
                    "--previous-filenames",
                    "src/sentry/models/old_name.py",
                    "--output",
                    str(output),
                    "--github-output",
                ],
                {"GITHUB_OUTPUT": str(gh_output)},
            )

        gh = gh_output.read_text()
        assert "has-selected-tests=true" in gh
        assert f"test-count={1 + len(ALWAYS_RUN_TESTS)}" in gh
        expected_output = sorted({"tests/sentry/test_old_name.py"} | ALWAYS_RUN_TESTS)
        assert output.read_text().splitlines() == expected_output

    def test_renamed_file_without_previous_misses_coverage(self, tmp_path):
        """Without --previous-filenames, a renamed file gets no coverage hits."""
        db_path = tmp_path / "coverage.db"
        _create_coverage_db(
            str(db_path),
            {
                "../sentry/src/sentry/models/old_name.py": [
                    "../sentry/tests/sentry/test_old_name.py::T::test|run",
                ],
            },
        )
        gh_output = tmp_path / "gh_output"
        gh_output.write_text("")

        _run(
            [
                "--coverage-db",
                str(db_path),
                "--changed-files",
                "src/sentry/models/new_name.py",
                "--github-output",
            ],
            {"GITHUB_OUTPUT": str(gh_output)},
        )

        gh = gh_output.read_text()
        assert "has-selected-tests=true" in gh
        assert f"test-count={len(ALWAYS_RUN_TESTS)}" in gh

    def test_static_import_results_unioned_with_coverage(self, tmp_path):
        """Static import results are unioned with coverage regardless of whether coverage found anything."""
        db_path = tmp_path / "coverage.db"
        _create_coverage_db(
            str(db_path),
            {
                "../sentry/src/sentry/seer/explorer/client_models.py": [
                    "../sentry/tests/sentry/seer/explorer/test_explorer_client.py::T::test|run",
                ],
            },
        )
        output = tmp_path / "output.txt"
        gh_output = tmp_path / "gh_output"
        gh_output.write_text("")

        static_result = {"tests/sentry/seer/endpoints/test_group_ai_autofix.py"}

        with mock.patch(
            "compute_sentry_selected_tests.find_test_imports", return_value=static_result
        ):
            with mock.patch("compute_sentry_selected_tests.Path.exists", return_value=True):
                _run(
                    [
                        "--coverage-db",
                        str(db_path),
                        "--changed-files",
                        "src/sentry/seer/explorer/client_models.py",
                        "--output",
                        str(output),
                        "--github-output",
                    ],
                    {"GITHUB_OUTPUT": str(gh_output)},
                )

        gh = gh_output.read_text()
        assert "has-selected-tests=true" in gh
        assert f"test-count={2 + len(ALWAYS_RUN_TESTS)}" in gh
        expected = sorted(
            {
                "tests/sentry/seer/explorer/test_explorer_client.py",
                "tests/sentry/seer/endpoints/test_group_ai_autofix.py",
            }
            | ALWAYS_RUN_TESTS
        )
        assert output.read_text().splitlines() == expected

    def test_missing_db_returns_error(self):
        ret = _run(["--coverage-db", "/nonexistent/coverage.db", "--changed-files", "foo.py"])
        assert ret == 1

    def test_endpoint_path_force_includes_public_api_matrix(self, tmp_path):
        db_path = tmp_path / "coverage.db"
        _create_coverage_db(str(db_path), {})
        output = tmp_path / "output.txt"
        gh_output = tmp_path / "gh_output"
        gh_output.write_text("")

        with mock.patch("compute_sentry_selected_tests.Path.exists", return_value=True):
            _run(
                [
                    "--coverage-db",
                    str(db_path),
                    "--changed-files",
                    "src/sentry/api/endpoints/views.py",
                    "--output",
                    str(output),
                    "--github-output",
                ],
                {"GITHUB_OUTPUT": str(gh_output)},
            )

        selected = set(output.read_text().splitlines())
        assert PUBLIC_API_MATRIX_TEST in selected
        assert selected == ALWAYS_RUN_TESTS | {PUBLIC_API_MATRIX_TEST}
        assert "has-selected-tests=true" in gh_output.read_text()

    def test_non_endpoint_source_does_not_force_public_api_matrix(self, tmp_path):
        db_path = tmp_path / "coverage.db"
        _create_coverage_db(str(db_path), {})
        output = tmp_path / "output.txt"
        gh_output = tmp_path / "gh_output"
        gh_output.write_text("")

        with mock.patch("compute_sentry_selected_tests.Path.exists", return_value=True):
            _run(
                [
                    "--coverage-db",
                    str(db_path),
                    "--changed-files",
                    "src/sentry/utils/thing.py",
                    "--output",
                    str(output),
                    "--github-output",
                ],
                {"GITHUB_OUTPUT": str(gh_output)},
            )

        assert set(output.read_text().splitlines()) == ALWAYS_RUN_TESTS
        assert PUBLIC_API_MATRIX_TEST not in output.read_text()

    def test_selective_includes_coverage_blind_tests(self, tmp_path: Path) -> None:
        db_path = tmp_path / "coverage.db"
        _create_coverage_db(str(db_path), {})
        output = tmp_path / "output.txt"
        blind = {"tests/sentry/test_blind.py": ["runs a subprocess (subprocess.run)"]}

        with (
            mock.patch("compute_sentry_selected_tests.Path.exists", return_value=True),
            mock.patch("compute_sentry_selected_tests._coverage_blind_tests", return_value=blind),
        ):
            _run(
                [
                    "--coverage-db",
                    str(db_path),
                    "--changed-files",
                    "src/sentry/utils/thing.py",
                    "--output",
                    str(output),
                ]
            )

        assert set(output.read_text().splitlines()) == ALWAYS_RUN_TESTS | set(blind)


class TestCoverageBlindTests:
    def test_skips_excluded_tests(self, tmp_path: Path) -> None:
        script = "import subprocess\n\ndef test_it():\n    subprocess.run(['true'])\n"
        for path in (
            "tests/sentry/test_blind.py",
            "tests/sentry/test_wsgi.py",
            "tests/acceptance/test_blind.py",
            "tests/sentry/helper.py",
        ):
            (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / path).write_text(script)

        assert list(_coverage_blind_tests(tmp_path)) == ["tests/sentry/test_blind.py"]


_FLAGS_FILE = "src/sentry/features/temporary.py"
_OLD_FLAG = (
    '    manager.add("organizations:old-thing", OrganizationFeature, '
    "FeatureHandlerStrategy.FLAGPOLE, api_expose=True)\n"
)
_NEW_FLAG = _OLD_FLAG.replace("old-thing", "new-thing")
_OTHER_FLAG = _OLD_FLAG.replace("old-thing", "other-thing")
_FLAGS_BASE = f"""\
def register_temporary_features(manager):
    # fmt: off
    # Enable the old thing
{_OLD_FLAG}{_OTHER_FLAG}    # fmt: on
"""


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=test", "-c", "user.email=test@example.com", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def _add_line(line: str) -> str:
    return _FLAGS_BASE.replace(_OLD_FLAG, _OLD_FLAG + line)


def _expected_tests(module: str) -> list[str]:
    return sorted(
        {
            "tests/sentry/features/test_manager.py",
            f"tests/sentry/{module}/test_base_absolute.py",
            f"tests/sentry/{module}/test_base_relative.py",
            f"tests/sentry/{module}/test_covers_check.py",
            f"tests/sentry/{module}/test_covers_unscoped.py",
            f"tests/sentry/{module}/test_imports_constant.py",
            f"tests/sentry/{module}/test_names_flag.py",
            f"tests/sentry/{module}/test_names_unscoped.py",
        }
        | FEATURE_ENUMERATION_TESTS
    )


class TestFlagRegistrationSelection:
    @pytest.fixture
    def repo(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        repo = tmp_path / "repo"
        files = {
            _FLAGS_FILE: _FLAGS_BASE,
            "tests/sentry/features/test_manager.py": "def test_it(): pass\n",
            "tests/sentry/test_unrelated.py": "def test_it(): pass\n",
            # Loop over the registry, so they name no flag.
            **dict.fromkeys(FEATURE_ENUMERATION_TESTS, "def test_it(): pass\n"),
        }
        for flag in ("old-thing", "new-thing"):
            module = flag.replace("-", "_")
            files |= {
                # Run by a test that coverage knows, once with the full name and
                # once with a name that gets its scope at runtime.
                f"src/sentry/{module}/check.py": f'has("organizations:{flag}")\n',
                f"src/sentry/{module}/unscoped.py": f'NAMES = {{"{flag}"}}\n',
                f"tests/sentry/{module}/test_covers_check.py": "def test_it(): pass\n",
                f"tests/sentry/{module}/test_covers_unscoped.py": "def test_it(): pass\n",
                # Only runs at import time, so coverage links it to no test.
                f"src/sentry/{module}/constants.py": f'FLAG = "organizations:{flag}"\n',
                f"tests/sentry/{module}/test_imports_constant.py": (
                    f"from sentry.{module}.constants import FLAG\n\ndef test_it(): pass\n"
                ),
                f"tests/sentry/{module}/test_names_flag.py": (
                    f'def test_it():\n    assert "organizations:{flag}"\n'
                ),
                f"tests/sentry/{module}/test_names_unscoped.py": f"NAMES = {{'{flag}'}}\n",
                # Import a test file that names the flag, one through the other.
                f"tests/sentry/{module}/test_base_absolute.py": (
                    f"from tests.sentry.{module}.test_names_flag import Base\n"
                ),
                f"tests/sentry/{module}/test_base_relative.py": (
                    "from .test_base_absolute import Base\n"
                ),
            }
        for path, text in files.items():
            (repo / path).parent.mkdir(parents=True, exist_ok=True)
            (repo / path).write_text(text)
        _git(repo, "init", "-q")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "base")
        monkeypatch.chdir(repo)
        return repo

    def _select(self, repo: Path, flags: str, base_rev: str | None = "HEAD^1") -> list[str] | None:
        """Commit flags as the new temporary.py. Returns None for the full suite."""
        (repo / _FLAGS_FILE).write_text(flags)
        _git(repo, "commit", "-q", "-a", "-m", "change")
        return self._select_head(repo, base_rev)

    def _select_head(self, repo: Path, base_rev: str | None = "HEAD^1") -> list[str] | None:
        db_path = repo.parent / "coverage.db"
        _create_coverage_db(
            str(db_path),
            {
                f"../sentry/src/sentry/{module}/{source}.py": [
                    f"../sentry/tests/sentry/{module}/test_covers_{source}.py::test_it|run"
                ]
                for module in ("old_thing", "new_thing")
                for source in ("check", "unscoped")
            },
        )
        output = repo.parent / "output.txt"
        gh_output = repo.parent / "gh_output"
        args = ["--coverage-db", str(db_path), "--changed-files", _FLAGS_FILE]
        if base_rev:
            args += ["--base-rev", base_rev]
        exit_code = _run(
            [*args, "--output", str(output), "--github-output"], {"GITHUB_OUTPUT": str(gh_output)}
        )
        assert exit_code == 0
        if "has-selected-tests=false" in gh_output.read_text():
            return None
        return output.read_text().splitlines()

    @pytest.mark.parametrize(
        ("flags", "module"),
        [
            pytest.param(_add_line(_NEW_FLAG), "new_thing", id="added"),
            pytest.param(_FLAGS_BASE.replace(_OLD_FLAG, ""), "old_thing", id="removed"),
        ],
    )
    def test_flag_selects_tests_that_reach_it(self, repo: Path, flags: str, module: str) -> None:
        assert self._select(repo, flags) == _expected_tests(module)

    def test_merge_commit_ignores_flags_from_the_base_branch(self, repo: Path) -> None:
        """GitHub checks out a merge of the PR into a base that has moved on."""
        flags_file = repo / _FLAGS_FILE
        _git(repo, "checkout", "-q", "-b", "pr")
        flags_file.write_text(_add_line(_NEW_FLAG))
        _git(repo, "commit", "-q", "-a", "-m", "add new flag")
        _git(repo, "checkout", "-q", "-")
        # Runs the full suite if the selector counts it as part of the PR.
        base_flag = _NEW_FLAG.replace("new-thing", "base-thing").replace("api_expose", "default")
        flags_file.write_text(
            _FLAGS_BASE.replace("    # fmt: off\n", f"{base_flag}    # fmt: off\n")
        )
        _git(repo, "commit", "-q", "-a", "-m", "add base flag")
        _git(repo, "merge", "-q", "--no-ff", "-m", "merge", "pr")

        assert self._select_head(repo) == _expected_tests("new_thing")

    @pytest.mark.parametrize(
        ("path", "text"),
        [
            pytest.param(
                "tests/sentry/shared/conftest.py",
                "@pytest.fixture\ndef enabled(): Feature('organizations:new-thing')\n",
                id="fixture",
            ),
            pytest.param(
                "tests/sentry/shared/__init__.py",
                'FEATURES = {"organizations:new-thing": True}\n',
                id="package-helper",
            ),
            pytest.param("fixtures/shared.py", 'FLAG = "organizations:new-thing"\n', id="fixtures"),
            pytest.param(
                "tests/sentry/shared/base.py",
                "from tests.sentry.new_thing.test_names_flag import Base\n",
                id="helper-importing-a-test-file",
            ),
        ],
    )
    def test_flag_reached_through_test_helper_runs_full_suite(
        self, repo: Path, path: str, text: str
    ) -> None:
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)

        assert self._select(repo, _add_line(_NEW_FLAG)) is None

    def test_comment_selects_no_flag_tests(self, repo: Path) -> None:
        assert self._select(repo, _add_line("    # Explain the old thing\n")) == []

    @pytest.mark.parametrize(
        "flags",
        [
            pytest.param(_FLAGS_BASE.replace("api_expose=True", "api_expose=False"), id="edited"),
            pytest.param(
                _add_line(_NEW_FLAG.replace("api_expose=True", "default=True")), id="default-on"
            ),
            pytest.param(
                _add_line(_NEW_FLAG.replace("api_expose=True", "True")), id="default-on-positional"
            ),
            pytest.param(
                _FLAGS_BASE.replace(_OLD_FLAG + _OTHER_FLAG, _OTHER_FLAG + _OLD_FLAG),
                id="reordered",
            ),
            pytest.param(_add_line("    manager.add(\n"), id="multi-line"),
            pytest.param(_FLAGS_BASE + "\nTHRESHOLD = 1\n", id="code"),
            pytest.param(
                _add_line(_NEW_FLAG.replace("new-thing", "integrations-acme")),
                id="built-from-integration-key",
            ),
            pytest.param(
                _add_line(_NEW_FLAG.replace("new-thing", "issue-slow-thing-visible")),
                id="built-from-group-type-slug",
            ),
        ],
    )
    def test_other_changes_run_full_suite(self, repo: Path, flags: str) -> None:
        assert self._select(repo, flags) is None

    @pytest.mark.parametrize("base_rev", [None, "does-not-exist"])
    def test_missing_base_runs_full_suite(self, repo: Path, base_rev: str | None) -> None:
        assert self._select(repo, _add_line(_NEW_FLAG), base_rev) is None

    def test_flag_named_where_coverage_cant_map_runs_full_suite(self, repo: Path) -> None:
        server = repo / "src/sentry/conf/server.py"
        server.parent.mkdir(parents=True)
        server.write_text('SENTRY_FEATURES = {"organizations:new-thing": True}\n')

        assert self._select(repo, _add_line(_NEW_FLAG)) is None


class TestPublicApiMatrixPathTriggers:
    def test_matches_endpoint_paths(self):
        assert _changed_files_match_public_api_matrix_paths(
            [
                "src/sentry/api/endpoints/views.py",
                "src/sentry/issues/endpoints/organization_group_search_views.py",
                "src/sentry/utils/thing.py",
                "tests/sentry/api/endpoints/test_views.py",
            ]
        ) == [
            "src/sentry/api/endpoints/views.py",
            "src/sentry/issues/endpoints/organization_group_search_views.py",
        ]


class TestConfigPaths:
    """Assert every literal path in the selective testing config still exists on disk.

    Catches renames and deletions that would silently make a trigger or mapping
    entry dead — a renamed trigger file stops triggering the full suite; a renamed
    mapping source stops selecting its associated tests.
    """

    @pytest.mark.parametrize("trigger", [t for t in FULL_SUITE_TRIGGERS if isinstance(t, str)])
    def test_full_suite_triggers_exist(self, trigger: str) -> None:
        assert (_REPO_ROOT / trigger).exists(), _stale_msg(trigger)

    @pytest.mark.parametrize(
        "path",
        sorted(ALWAYS_RUN_TESTS | FEATURE_ENUMERATION_TESTS | {PUBLIC_API_MATRIX_TEST}),
    )
    def test_always_run_tests_exist(self, path: str) -> None:
        assert (_REPO_ROOT / path).exists(), _stale_msg(path, "test file")

    @pytest.mark.parametrize("path", sorted(EXTRA_FILE_TO_TEST_MAPPING))
    def test_extra_file_mapping_sources_exist(self, path: str) -> None:
        assert (_REPO_ROOT / path).exists(), _stale_msg(path)

    @pytest.mark.parametrize(
        "path",
        sorted({p for paths in EXTRA_FILE_TO_TEST_MAPPING.values() for p in paths}),
    )
    def test_extra_file_mapping_targets_exist(self, path: str) -> None:
        assert (_REPO_ROOT / path).exists(), _stale_msg(path, "test file")

    @pytest.mark.parametrize("prefix", sorted(EXTRA_DIR_TO_TEST_MAPPING))
    def test_extra_dir_mapping_prefixes_exist(self, prefix: str) -> None:
        assert (_REPO_ROOT / prefix).is_dir(), (
            f"Directory {prefix!r} no longer exists on disk.\n"
            f"  If this directory was renamed, update this prefix in the selective testing config.\n"
            f"  If it was deleted, remove this entry from the config too."
        )

    @pytest.mark.parametrize(
        "path",
        sorted({p for paths in EXTRA_DIR_TO_TEST_MAPPING.values() for p in paths}),
    )
    def test_extra_dir_mapping_targets_exist(self, path: str) -> None:
        assert (_REPO_ROOT / path).exists(), _stale_msg(path, "test file")
