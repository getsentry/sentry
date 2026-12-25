"""Tests for api-package-release-preflight.py."""

from __future__ import annotations

import importlib
import json
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

# Module has a hyphen in its name, so use importlib.
_mod = importlib.import_module("api-package-release-preflight")

RunPreflight = Callable[..., tuple[int, str]]

SPEC = '{"openapi": "3.0"}'
RPC = '{"rpc": 1}'


class FakeCommands:
    """Answers the git, gh, and node commands the script runs."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        tags: tuple[str, ...] = ("api@4.1.0", "api@4.0.0"),
        base: str | None = "api@4.1.0",
        released: dict[str, str] | None = None,
        package_diff: int = 0,
        breaking: str = "",
    ) -> None:
        self.tmp_path = tmp_path
        self.tags = tags
        self.base = base
        self.released = {_mod.SPEC_FILE: SPEC, _mod.RPC_FILE: RPC} if released is None else released
        self.package_diff = package_diff
        self.breaking = breaking

    def git(self, *args: str, timeout: int = 60) -> subprocess.CompletedProcess[str]:
        if args[0] == "describe":
            if self.base is None:
                return subprocess.CompletedProcess(args, 128, "", "fatal: No names found")
            return subprocess.CompletedProcess(args, 0, f"{self.base}\n", "")
        if args[0] == "diff":
            return subprocess.CompletedProcess(args, self.package_diff, "", "")
        raise AssertionError(f"unexpected git {args}")

    def output(self, *args: str, timeout: int = 60) -> str:
        if args[:2] == ("git", "fetch"):
            return ""
        if args[:4] == ("git", "-c", "versionsort.suffix=-", "tag"):
            return "\n".join(self.tags)
        if args[:2] == ("git", "rev-parse"):
            return "abc123"
        if args[:3] == ("gh", "release", "view"):
            return json.dumps({"assets": [{"name": name} for name in self.released]})
        if args[:3] == ("gh", "release", "download"):
            into = Path(args[args.index("--dir") + 1])
            for name, content in self.released.items():
                (into / name).write_text(content)
            return ""
        if args[0] == "node":
            assert args[2:] == (self.base, "abc123")
            return self.breaking
        raise AssertionError(f"unexpected command {args}")


@pytest.fixture
def run_preflight(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> RunPreflight:
    spec_dir = tmp_path / "spec"
    spec_dir.mkdir()
    (spec_dir / _mod.SPEC_FILE).write_text(SPEC)
    (spec_dir / _mod.RPC_FILE).write_text(RPC)
    github_output = tmp_path / "github-output"
    github_output.touch()
    monkeypatch.setenv("SPEC_DIR", str(spec_dir))
    monkeypatch.setenv("GITHUB_REPOSITORY", "getsentry/sentry")
    monkeypatch.setenv("GITHUB_OUTPUT", str(github_output))

    def run(*, spec: str = SPEC, rpc: str = RPC, **fake_options: object) -> tuple[int, str]:
        (spec_dir / _mod.SPEC_FILE).write_text(spec)
        (spec_dir / _mod.RPC_FILE).write_text(rpc)
        fake = FakeCommands(tmp_path, **fake_options)  # type: ignore[arg-type]
        monkeypatch.setattr(_mod, "git", fake.git)
        monkeypatch.setattr(_mod, "output", fake.output)
        code = _mod.main()
        return code, github_output.read_text()

    return run


@pytest.mark.parametrize(
    ("spec_changed", "package_changed", "rpc_changed", "breaking", "bump"),
    [
        (True, True, True, "", "minor"),
        (True, False, False, "abc123 feat!: Remove a field", "major"),
        (False, True, True, "", "auto"),
        (False, False, True, "", "patch"),
    ],
)
def test_choose_bump(
    spec_changed: bool, package_changed: bool, rpc_changed: bool, breaking: str, bump: str
) -> None:
    assert (
        _mod.choose_bump(
            spec_changed=spec_changed,
            package_changed=package_changed,
            rpc_changed=rpc_changed,
            breaking=breaking,
        )
        == bump
    )


def test_choose_bump_skips_when_nothing_changed() -> None:
    with pytest.raises(_mod.Skip):
        _mod.choose_bump(spec_changed=False, package_changed=False, rpc_changed=False, breaking="")


def test_spec_change_releases_a_minor(run_preflight: RunPreflight) -> None:
    assert run_preflight(spec='{"openapi": "3.1"}') == (0, "version=minor\n")


def test_breaking_spec_change_releases_a_major(run_preflight: RunPreflight) -> None:
    assert run_preflight(spec='{"openapi": "3.1"}', breaking="abc123 feat!: Remove a field") == (
        0,
        "version=major\n",
    )


def test_package_change_lets_craft_pick_the_bump(run_preflight: RunPreflight) -> None:
    assert run_preflight(package_diff=1) == (0, "version=auto\n")


def test_rpc_change_releases_a_patch(run_preflight: RunPreflight) -> None:
    assert run_preflight(rpc='{"rpc": 2}') == (0, "version=patch\n")


def test_file_missing_from_the_release_counts_as_changed(run_preflight: RunPreflight) -> None:
    assert run_preflight(released={_mod.SPEC_FILE: SPEC}) == (0, "version=patch\n")


def test_skips_when_nothing_changed(run_preflight: RunPreflight) -> None:
    assert run_preflight() == (0, "")


def test_skips_before_the_first_release(run_preflight: RunPreflight) -> None:
    assert run_preflight(base=None, tags=()) == (0, "")


def test_skips_when_head_predates_the_latest_release(run_preflight: RunPreflight) -> None:
    assert run_preflight(spec='{"openapi": "3.1"}', tags=("api@4.2.0", "api@4.1.0")) == (0, "")


def test_skips_after_a_prerelease(run_preflight: RunPreflight) -> None:
    assert run_preflight(
        spec='{"openapi": "3.1"}', base="api@5.0.0-rc.0", tags=("api@5.0.0-rc.0", "api@4.1.0")
    ) == (0, "")


def test_fails_when_the_release_has_no_spec_files(run_preflight: RunPreflight) -> None:
    with pytest.raises(SystemExit) as exc:
        run_preflight(released={})
    assert exc.value.code == 1


def test_fails_without_a_built_spec(run_preflight: RunPreflight, tmp_path: Path) -> None:
    (tmp_path / "spec" / _mod.SPEC_FILE).unlink()
    assert _mod.main() == 1
