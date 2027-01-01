#!/usr/bin/env python3
"""Compute which sentry tests to run based on coverage data and changed files.

Uses getsentry's combined coverage DB (downloaded from GCS) to map changed
source files to affected test files. Only outputs sentry tests.

The coverage DB stores sentry paths with a ../sentry/ prefix (relative to
getsentry rootdir). This script handles the translation.

Usage:
    python3 compute-sentry-selected-tests.py \
        --coverage-db .coverage.combined \
        --changed-files "src/sentry/models/organization.py tests/sentry/test_org.py" \
        --base-rev HEAD^1
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import subprocess
import sys
from difflib import SequenceMatcher
from importlib.util import resolve_name
from pathlib import Path

from count_test_items import count_tests_in_file
from find_coverage_blind_tests import find_coverage_blind_tests
from find_test_imports import find_test_imports
from selected_tests_common import PYTHON_FULL_SUITE_TRIGGERS, covering_contexts, matches_trigger

# -- Path conventions --
# The coverage DB stores paths relative to the getsentry rootdir:
#   sentry sources: ../sentry/src/sentry/...
#   sentry tests:   ../sentry/tests/...
DB_PREFIX = "../sentry/"
DB_TEST_PREFIX = "../sentry/tests/"

# Known sentry test directory names.
TEST_DIRS = (
    "tests/apigw/",
    "tests/sentry/",
    "tests/snuba/",
    "tests/relay_integration/",
    "tests/symbolicator/",
    "tests/social_auth/",
    "tests/sentry_plugins/",
    "tests/integration/",
)

# In selected_tests_common.py because the acceptance selector uses them too.
FULL_SUITE_TRIGGERS: list[str | re.Pattern[str]] = PYTHON_FULL_SUITE_TRIGGERS

EXCLUDED_TEST_FILES: set[str] = {
    "tests/sentry/test_wsgi.py",
}

EXTRA_FILE_TO_TEST_MAPPING: dict[str, list[str]] = {
    ".github/CODEOWNERS": ["tests/sentry/api/test_api_owners.py"],
    "static/app/data/controlsiloUrlPatterns.ts": [
        "tests/sentry/management/commands/test_generate_controlsilo_urls.py"
    ],
    # JSON/binary files not tracked by coverage DB
    "src/sentry/issues/event.schema.json": ["tests/sentry/issues/test_json_schemas.py"],
    "fixtures/test.mmdb": ["tests/sentry/utils/test_geo.py"],
    # Backup/restore golden fixtures — coverage won't see non-Python files
    "fixtures/backup/fresh-install.json": ["tests/sentry/backup/test_imports.py"],
    "fixtures/backup/user-with-minimum-privileges.json": ["tests/sentry/backup/test_rpc.py"],
    "fixtures/backup/single-integration.json": ["tests/sentry/backup/test_validate.py"],
    "fixtures/backup/single-option.json": ["tests/sentry/backup/test_validate.py"],
    # VERSION is set at import time, so coverage only sees startup context, and
    # the static import scan doesn't match `import sentry` to this file.
    "src/sentry/__init__.py": ["tests/sentry/test_version.py"],
    # Looks up the REGION_PINNED_URL_NAMES routes, which register at import time, so
    # a route renamed here never runs under this test's coverage context.
    "src/sentry/api/urls.py": ["tests/sentry/hybridcloud/apigateway/test_apigateway.py"],
}

# Like EXTRA_FILE_TO_TEST_MAPPING but keys are directory prefixes: any changed file
# whose path starts with the prefix will trigger the listed tests.
EXTRA_DIR_TO_TEST_MAPPING: dict[str, list[str]] = {
    # test_client.py reads the published CloudFormation template JSON; coverage won't see it
    "src/sentry/integrations/aws/cloudformation/": ["tests/sentry/integrations/aws/test_client.py"],
    # 74 parametrized JSON fixtures loaded via os.listdir(); coverage won't see them
    "fixtures/search-syntax/": ["tests/sentry/api/test_event_search.py"],
}

EXCLUDED_TEST_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"^tests/(acceptance|apidocs|js|tools)/"),
]

# Tests that should always be run even if not explicitly selected.
# find_coverage_blind_tests.py also finds tests that run a subprocess, read
# source, or walk a registry, and those always run too. Add a test here when
# that scan doesn't flag it.
ALWAYS_RUN_TESTS: set[str] = {
    "tests/sentry/taskworker/test_config.py",
    "tests/sentry/management/commands/test_generate_controlsilo_urls.py",
    # apigw must stay in sync with sentry (url -> silo mapping, model queries),
    # so any backend change can affect these. Coverage can't attribute the
    # routing test to source files: both the django url conf and the apigw
    # routing table are built at import time, before any per-test coverage
    # context is active.
    "tests/apigw/test_db.py",
    "tests/apigw/test_routing.py",
    # Both of these tests check global codebase invariants via runtime discovery —
    # the same reason the apigw tests above are always run. Coverage can't attribute
    # them to individual source files because the discovery happens at startup,
    # before per-test coverage contexts are active:
    #   test_base.py: walks all endpoint subclasses to check for silo decorators
    #   test_validate.py: walks the Django ORM registry (get_exportable_sentry_models)
    #     to assign comparators — __relocation_scope__ changes on any model are invisible
    "tests/sentry/silo/test_base.py",
    "tests/sentry/backup/test_validate.py",
    # Freezes option registrations, which happen at import time anywhere in src/.
    "tests/sentry/options/test_legacy_options.py",
    # Counts request.user patterns by parsing every file in src/ with ast, so it
    # reads source without executing it and coverage never links it to a change.
    "tests/sentry/auth/test_principal.py",
    # Finds SentryAPIException subclasses via __subclasses__() at collection time and
    # parses each __init__ with inspect.getsource + ast, so an exception edited in any
    # module never runs under this test's coverage context.
    "tests/sentry/apidocs/test_error_codes.py",
    # Walks every SentryPermission subclass via __subclasses__() and reads its
    # scope_map, a class attribute set at import time, so a scope_map edit in any
    # endpoint module never runs under this test's coverage context.
    "tests/sentry/api/bases/test_organization.py",
    # Walks the URL conf and reads each endpoint permission's scope_map, set at
    # import time, so a scope_map edit in any endpoint module never runs under
    # this test's coverage context.
    "tests/sentry/auth/test_scope_bundles.py",
    # Walks action_handler_registry and reads each handler's config_schema and
    # data_schema, class attributes set at import time, so a schema edit in any
    # handler module never runs under this test's coverage context.
    "tests/sentry/workflow_engine/endpoints/serializers/test_response_schemas.py",
    # Regenerates TypedDicts from JSON Schemas that include enums built from the
    # group type registry, which fills at import time, so a change in import order
    # anywhere in src/ can change the output without running under this test's
    # coverage context.
    "tests/sentry/apidocs/test_generate_schema_types.py",
    # Walks the URL conf with a worklist, which the scan doesn't flag, and reads the
    # responses each endpoint's @extend_schema declares at import time, so an endpoint
    # edit never runs under this test's coverage context.
    "tests/sentry/apidocs/test_deprecated_responses.py",
    # Compares monitorAggregates.generated.json with EAP_MONITOR_FUNCTIONS, which
    # is built at import time from the EAP span and log definitions, so an
    # aggregate edit there never runs under this test's coverage context.
    "tests/sentry/workflow_engine/endpoints/validators/test_metric_data_source_schema.py",
}

# FULL_SUITE_TRIGGERS covers src/sentry/features/ because flags register at
# import time, so coverage never maps a registration to a test. A change that
# only adds or removes flags here can still be mapped: it can only break code
# that names those flags, or that loops over the whole registry.
FEATURE_FLAGS_FILE = "src/sentry/features/temporary.py"
FEATURE_REGISTRY_TESTS = "tests/sentry/features/"
# Tests of the code that calls features.all(). Listed because mapping that code
# through coverage would add over 100 test files, most of which only serialize a
# project.
FEATURE_ENUMERATION_TESTS: set[str] = {
    "tests/sentry/api/serializers/test_organization.py",
    "tests/sentry/api/serializers/test_project.py",
    "tests/sentry/seer/endpoints/test_organization_seer_rpc.py",
    "tests/sentry/seer/endpoints/test_seer_rpc.py",
}
# temporary.py keeps every registration on one line under `# fmt: off`. A flag
# that's on by default doesn't match, because it affects tests that never name it.
FLAG_REGISTRATION_RE = re.compile(
    r'^\s*manager\.add\("([^"]+)", \w+, [\w.]+'
    r"(?:, (?:api_expose=(?:True|False)|default=False))*\)\s*(?:#.*)?$"
)
# Code also builds these names at runtime, from an integration's key or a group
# type's slug, so no search finds every test that depends on the flag.
RUNTIME_FLAG_NAME_RE = re.compile(
    r"^organizations:(integrations-|issue-.+-(visible|ingest|post-process-group)$)"
)
# Matches `from tests.a.test_b import C`, `from .test_b import C` and
# `from ..a import test_b`.
TEST_FILE_IMPORT_RE = re.compile(r"^\s*from (?=.*\btest_)([\w.]+) import (.*)$", re.MULTILINE)

# Seer public-API matrix discovers published mutations at collection time, so
# endpoint module edits (including publish_status flips) need an explicit include.
PUBLIC_API_MATRIX_TEST = "tests/sentry/seer/endpoints/test_organization_agent_token.py"
PUBLIC_API_MATRIX_PATH_TRIGGERS: list[re.Pattern[str]] = [
    # Endpoint modules live under */endpoints/ across product areas.
    re.compile(r"^src/sentry/.*/endpoints/.*\.py$"),
]


def _is_test(path: str) -> bool:
    return any(path.startswith(d) for d in TEST_DIRS)


def _coverage_blind_tests(repo_root: Path) -> dict[str, list[str]]:
    test_files = [
        path.relative_to(repo_root).as_posix()
        for test_dir in TEST_DIRS
        for path in sorted((repo_root / test_dir).rglob("test_*.py"))
    ]
    return find_coverage_blind_tests(
        [f for f in test_files if f not in EXCLUDED_TEST_FILES], repo_root
    )


def _changed_files_match_public_api_matrix_paths(changed_files: list[str]) -> list[str]:
    return [
        f
        for f in changed_files
        if any(matches_trigger(f, t) for t in PUBLIC_API_MATRIX_PATH_TRIGGERS)
    ]


def changed_flag_names(base_rev: str) -> set[str] | None:
    """Flags that the change adds to or removes from FEATURE_FLAGS_FILE since base_rev.

    None when it changes anything else there, such as a flag's arguments or
    position, a flag that's on by default or named at runtime, or code, because
    those can affect tests that never name the flag.
    """
    try:
        old = subprocess.run(
            ["git", "show", f"{base_rev}:{FEATURE_FLAGS_FILE}"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        new = Path(FEATURE_FLAGS_FILE).read_text()
    except (OSError, subprocess.CalledProcessError):
        return None

    old_lines = old.splitlines()
    new_lines = new.splitlines()
    names: dict[str, set[str]] = {"added": set(), "removed": set()}
    matcher = SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    for tag, old_start, old_end, new_start, new_end in matcher.get_opcodes():
        if tag == "equal":
            continue
        changed_lines = [("removed", line) for line in old_lines[old_start:old_end]]
        changed_lines += [("added", line) for line in new_lines[new_start:new_end]]
        for kind, line in changed_lines:
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            match = FLAG_REGISTRATION_RE.match(line)
            if match is None or RUNTIME_FLAG_NAME_RE.match(match[1]):
                return None
            names[kind].add(match[1])
    if names["added"] & names["removed"]:
        return None
    return names["added"] | names["removed"]


def _files_naming_flags(names: set[str]) -> set[str]:
    # Some code keeps the name without its scope, such as "similarity-embeddings",
    # and adds "projects:" later. The quotes keep a flag such as
    # "organizations:create" from matching every file with the word "create".
    unscoped = {name.partition(":")[2] for name in names}
    terms = names | {f"{quote}{name}{quote}" for name in unscoped for quote in "\"'"}
    found: set[str] = set()
    for root in ("src", "tests", "fixtures"):
        for path in Path(root).rglob("*.py"):
            text = path.read_text(encoding="utf-8", errors="ignore")
            if any(term in text for term in terms):
                found.add(path.as_posix())
    return found


def _with_importers(test_files: set[str]) -> set[str]:
    """Add the files in tests/ that import test_files, directly or through each other.

    Test files share base classes this way, and coverage only records src/.
    """
    importers: dict[str, set[str]] = {}
    for path in Path("tests").rglob("*.py"):
        text = path.read_text(encoding="utf-8", errors="ignore")
        for module, names in TEST_FILE_IMPORT_RE.findall(text):
            module = resolve_name(module, ".".join(path.parent.parts))
            for imported in (module, *(f"{module}.{name}" for name in re.findall(r"\w+", names))):
                importers.setdefault(imported, set()).add(path.as_posix())

    found = set(test_files)
    pending = list(test_files)
    while pending:
        module = pending.pop().removesuffix(".py").replace("/", ".")
        new = importers.get(module, set()) - found
        found |= new
        pending += new
    return found


def _query_coverage(coverage_db_path: str, db_file_paths: list[str]) -> set[str]:
    """Query coverage DB for test contexts covering the given source files."""
    covered = covering_contexts(coverage_db_path, db_file_paths)
    test_contexts: set[str] = set()
    for file_path in db_file_paths:
        contexts = covered.get(file_path)
        if contexts is None:
            print(f"  No coverage data for: {file_path}")
        elif contexts:
            print(f"  {file_path} -> {len(contexts)} test context(s)")
            test_contexts.update(contexts)

    # Extract sentry test file paths from contexts.
    # DB context format: '../sentry/tests/sentry/foo.py::Class::test|run'
    test_files: set[str] = set()
    for context in test_contexts:
        db_path = context.split("::", 1)[0]
        if db_path.startswith(DB_TEST_PREFIX):
            # ../sentry/tests/sentry/foo.py -> tests/sentry/foo.py
            test_files.add(db_path[len(DB_PREFIX) :])

    return test_files


def _query_test_counts(coverage_db_path: str, test_files: list[str]) -> dict[str, int]:
    """Count distinct test ids per test file, including generated and parametrized tests."""
    wanted = {DB_PREFIX + f: f for f in test_files}
    tests: dict[str, set[str]] = {f: set() for f in test_files}
    conn = sqlite3.connect(coverage_db_path)
    try:
        for (context,) in conn.execute("SELECT context FROM context WHERE context LIKE '%::%'"):
            f = wanted.get(context.split("::", 1)[0])
            if f is not None:
                # Contexts are '<nodeid>|run', '<nodeid>|setup' and '<nodeid>|teardown'.
                tests[f].add(context.rsplit("|", 1)[0])
    finally:
        conn.close()
    return {f: len(ids) for f, ids in tests.items() if ids}


def main() -> int:
    parser = argparse.ArgumentParser(description="Compute selected sentry tests from coverage data")
    parser.add_argument("--coverage-db", required=True, help="Path to coverage SQLite database")
    parser.add_argument(
        "--changed-files",
        required=True,
        help="Space-separated changed files relative to sentry repo root",
    )
    parser.add_argument(
        "--previous-filenames",
        default="",
        help="Space-separated previous filenames for renamed files (queried against coverage DB)",
    )
    parser.add_argument(
        "--base-rev",
        help=f"Revision the change is based on. Lets a change to {FEATURE_FLAGS_FILE} that "
        "only adds or removes flags skip the full suite",
    )
    parser.add_argument("--output", help="Output file path for selected test files (one per line)")
    parser.add_argument("--github-output", action="store_true", help="Write to GITHUB_OUTPUT")
    args = parser.parse_args()

    coverage_db = Path(args.coverage_db)
    if not coverage_db.exists():
        print(f"Error: Coverage database not found: {coverage_db}", file=sys.stderr)
        return 1

    changed = [f.strip() for f in args.changed_files.split() if f.strip()]
    previous_filenames = [f.strip() for f in args.previous_filenames.split() if f.strip()]

    selective_applied = False

    if not changed:
        print("No changed files provided, running full test suite")
        affected_test_files: set[str] = set()
    else:
        flag_names = None
        if args.base_rev and FEATURE_FLAGS_FILE in changed:
            flag_names = changed_flag_names(args.base_rev)
        # Code that names an added or removed flag is mapped as if it changed,
        # so tests that reach it through a helper are selected too. Code that
        # coverage can't map, such as a default in conf/server.py, still runs
        # the full suite. So does a fixture or helper outside src/, because
        # coverage only records src/ and pytest injects fixtures without an import.
        flag_sources: list[str] = []
        flag_tests: set[str] = set()
        flag_helpers: list[str] = []
        if flag_names:
            print(f"Flags added or removed: {', '.join(sorted(flag_names))}")
            naming_flags = _files_naming_flags(flag_names)
            flag_sources = sorted(
                f for f in naming_flags if f.startswith("src/") and f not in changed
            )
            flag_tests = _with_importers({f for f in naming_flags if not f.startswith("src/")})
            flag_helpers = sorted(f for f in flag_tests if not Path(f).name.startswith("test_"))
            flag_tests |= FEATURE_ENUMERATION_TESTS
            flag_tests.update(p.as_posix() for p in Path(FEATURE_REGISTRY_TESTS).rglob("test_*.py"))

        all_paths = changed + previous_filenames + flag_sources
        triggered_by = [
            f
            for f in all_paths
            if any(matches_trigger(f, t) for t in FULL_SUITE_TRIGGERS)
            and not (flag_names is not None and f == FEATURE_FLAGS_FILE)
        ] + flag_helpers
        if triggered_by:
            print(f"Full test suite triggered by: {', '.join(triggered_by)}")
            affected_test_files = set()
        else:
            selective_applied = True

            # Map repo-relative paths to DB format (add ../sentry/ prefix).
            # Include previous filenames for renames so the coverage DB
            # (which still stores the old path) can find the right tests.
            db_paths = [DB_PREFIX + f for f in changed + flag_sources]
            for old_name in previous_filenames:
                db_paths.append(DB_PREFIX + old_name)

            print(f"Computing selected tests for {len(changed)} changed files...")
            try:
                affected_test_files = _query_coverage(str(coverage_db), db_paths)
            except sqlite3.Error as e:
                print(f"Error querying coverage database: {e}", file=sys.stderr)
                return 1

            # Union with static import search so files invisible to coverage are still caught.
            changed_source_files = [
                f for f in changed + flag_sources if not _is_test(f) and f.endswith(".py")
            ]
            if changed_source_files:
                static_tests = find_test_imports(changed_source_files, Path.cwd())
                static_tests = {
                    f
                    for f in static_tests
                    if _is_test(f) and not any(p.search(f) for p in EXCLUDED_TEST_PATTERNS)
                }
                affected_test_files.update(static_tests)

            affected_test_files.update(flag_tests)
            affected_test_files -= EXCLUDED_TEST_FILES

            # Extra mapped files
            for f in changed:
                affected_test_files.update(EXTRA_FILE_TO_TEST_MAPPING.get(f, []))
                for prefix, tests in EXTRA_DIR_TO_TEST_MAPPING.items():
                    if f.startswith(prefix):
                        affected_test_files.update(tests)

            # Directly changed test files
            changed_tests = {
                f
                for f in changed
                if f.startswith("tests/")
                and f.endswith(".py")
                and not any(p.search(f) for p in EXCLUDED_TEST_PATTERNS)
            }
            existing_changed = {f for f in changed_tests if Path(f).exists()}
            if existing_changed:
                print(f"Including {len(existing_changed)} directly changed test files")
                affected_test_files.update(existing_changed)

            # Always run these tests
            affected_test_files.update(ALWAYS_RUN_TESTS)

            coverage_blind = _coverage_blind_tests(Path.cwd())
            if coverage_blind:
                print(f"Including {len(coverage_blind)} tests that coverage can't link to source:")
                for test_file, reasons in sorted(coverage_blind.items()):
                    print(f"  {test_file}: {'; '.join(reasons)}")
                affected_test_files.update(coverage_blind)

            endpoint_sources = _changed_files_match_public_api_matrix_paths(changed)
            if endpoint_sources:
                print(
                    "Including public API matrix test due to endpoint path(s): "
                    + ", ".join(endpoint_sources)
                )
                affected_test_files.add(PUBLIC_API_MATRIX_TEST)

    # Filter to sentry tests only (drop any getsentry tests from coverage)
    affected_test_files = {f for f in affected_test_files if _is_test(f)}

    # Filter out deleted test files
    existing_files = {f for f in affected_test_files if Path(f).exists()}
    deleted_files = affected_test_files - existing_files
    if deleted_files:
        print(
            f"Excluding {len(deleted_files)} deleted test file(s): "
            + ", ".join(sorted(deleted_files))
        )
        affected_test_files = existing_files

    output_tests = sorted(affected_test_files)
    if selective_applied or output_tests:
        print(f"Selected {len(output_tests)} test files")

    if args.output and (output_tests or selective_applied):
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("w") as f:
            for test_file in output_tests:
                f.write(f"{test_file}\n")
        print(f"Wrote selected tests to {output_path}")

    test_item_count = None
    if output_tests or selective_applied:
        coverage_counts: dict[str, int] = {}
        if output_tests:
            try:
                coverage_counts = _query_test_counts(str(coverage_db), output_tests)
            except sqlite3.Error as e:
                print(
                    f"Warning: could not count tests from coverage database: {e}", file=sys.stderr
                )
        item_counts: dict[str, int] = {}
        for test_file in output_tests:
            ast_count = count_tests_in_file(Path(test_file))
            coverage_count = coverage_counts.get(test_file, 0)
            if coverage_count > ast_count:
                print(f"  {test_file}: {coverage_count} tests in coverage DB, {ast_count} via AST")
            item_counts[test_file] = max(ast_count, coverage_count)
        test_item_count = sum(item_counts.values())
        print(f"Estimated {test_item_count} test items")

        if args.output:
            # pytest-selected.py balances shards with these.
            Path(args.output).with_suffix(".counts.json").write_text(json.dumps(item_counts))

    if args.github_output:
        github_output = os.environ.get("GITHUB_OUTPUT")
        if github_output:
            has_selected = bool(output_tests) or selective_applied
            with open(github_output, "a") as f:
                f.write(f"test-count={len(output_tests)}\n")
                if test_item_count is not None:
                    f.write(f"test-item-count={test_item_count}\n")
                f.write(f"has-selected-tests={'true' if has_selected else 'false'}\n")
            if has_selected:
                print(f"Wrote to GITHUB_OUTPUT: test-count={len(output_tests)}")

    for test_file in output_tests:
        print(f"  {test_file}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
