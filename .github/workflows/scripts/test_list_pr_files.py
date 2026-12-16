#!/usr/bin/env python3
"""Tests for list-pr-files.py."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
from pathlib import Path
from unittest import mock

import pytest

_script_path = Path(__file__).parent / "list-pr-files.py"
_spec = importlib.util.spec_from_file_location("list_pr_files", _script_path)
_mod = importlib.util.module_from_spec(_spec)
sys.modules["list_pr_files"] = _mod
_spec.loader.exec_module(_mod)

from list_pr_files import changed_files_outputs, main

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def _pages(*pages: list[dict]):
    """Fake urlopen that serves one page per call and records the requested URLs."""
    urls: list[str] = []
    responses = iter(pages)

    def urlopen(request, timeout):
        urls.append(request.full_url)
        return io.BytesIO(json.dumps(next(responses)).encode())

    return urls, urlopen


def _run_main(tmp_path: Path, urlopen, **env: str) -> dict[str, str]:
    output = tmp_path / "output"
    environ = {
        "GITHUB_API_URL": "https://api.github.com",
        "GITHUB_REPOSITORY": "getsentry/sentry",
        "PR_NUMBER": "42",
        "GH_TOKEN": "token",
        "GITHUB_OUTPUT": str(output),
        **env,
    }
    with mock.patch.dict("os.environ", environ, clear=True):
        with mock.patch("urllib.request.urlopen", urlopen):
            main()
    return dict(line.split("=", 1) for line in output.read_text().strip().split("\n"))


class TestMain:
    def test_writes_outputs_for_one_page(self, tmp_path):
        urls, urlopen = _pages([{"filename": "src/foo.py", "status": "modified"}])
        out = _run_main(tmp_path, urlopen)
        assert out == {"files": "src/foo.py", "previous-filenames": ""}
        assert urls == [
            "https://api.github.com/repos/getsentry/sentry/pulls/42/files?per_page=100&page=1"
        ]

    def test_follows_full_pages(self, tmp_path):
        page1 = [{"filename": f"f{i}.py", "status": "modified"} for i in range(100)]
        page2 = [{"filename": "b.py", "status": "renamed", "previous_filename": "old_b.py"}]
        urls, urlopen = _pages(page1, page2)
        out = _run_main(tmp_path, urlopen)
        assert out["files"].split()[-1] == "b.py"
        assert len(out["files"].split()) == 101
        assert out["previous-filenames"] == "old_b.py"
        assert [url.rsplit("=", 1)[1] for url in urls] == ["1", "2"]

    def test_stops_after_an_empty_page(self, tmp_path):
        page1 = [{"filename": f"f{i}.py", "status": "modified"} for i in range(100)]
        urls, urlopen = _pages(page1, [])
        out = _run_main(tmp_path, urlopen)
        assert len(out["files"].split()) == 100
        assert len(urls) == 2

    @pytest.mark.parametrize(
        "env",
        [{"PR_NUMBER": "42; rm -rf /"}, {"GITHUB_REPOSITORY": "getsentry/sentry/../x"}],
    )
    def test_rejects_invalid_input(self, tmp_path, env):
        urls, urlopen = _pages()
        with pytest.raises(SystemExit):
            _run_main(tmp_path, urlopen, **env)
        assert urls == []


class TestChangedFilesOutputs:
    def test_real_response_with_rename(self):
        """Vendored fixture from getsentry/sentry#111009 (3 modified + 1 renamed)."""
        fixture = json.loads((FIXTURES_DIR / "pr-files-with-rename.json").read_text())
        out = changed_files_outputs(fixture)

        files = out["files"].split()
        assert len(files) == 4
        assert "tests/sentry/hybridcloud/test_cell.py" in files
        assert ".agents/skills/hybrid-cloud-rpc/SKILL.md" in files

        assert out["previous-filenames"] == "tests/sentry/hybridcloud/test_region.py"

    def test_multiple_renames(self):
        out = changed_files_outputs(
            [
                {"filename": "b.py", "status": "renamed", "previous_filename": "a.py"},
                {"filename": "d.py", "status": "renamed", "previous_filename": "c.py"},
                {"filename": "e.py", "status": "added"},
            ]
        )
        assert out == {"files": "b.py d.py e.py", "previous-filenames": "a.py c.py"}

    def test_empty_list(self):
        assert changed_files_outputs([]) == {"files": "", "previous-filenames": ""}

    def test_too_many_files_runs_full_suite(self):
        """The API stops at 3000 files, so the list may be incomplete."""
        pr_files = [{"filename": f"f{i}.py", "status": "modified"} for i in range(3000)]
        assert changed_files_outputs(pr_files) == {"files": "", "previous-filenames": ""}

    def test_list_too_long_runs_full_suite(self):
        long_dir = "a" * 200
        pr_files = [
            {
                "filename": f"{long_dir}/new{i}.py",
                "status": "renamed",
                "previous_filename": f"{long_dir}/old{i}.py",
            }
            for i in range(200)
        ]
        assert changed_files_outputs(pr_files) == {"files": "", "previous-filenames": ""}
