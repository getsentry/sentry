#!/bin/sh
# Runs the acceptance tests across XDIST_WORKERS xdist workers, and stops a
# run that hangs after 20 minutes. The selenium plugin runs the pinned Chrome
# for Testing build that install-chrome-for-testing.sh installed.
set -eu

export PYTEST_ADDOPTS="${PYTEST_ADDOPTS:-} -n ${XDIST_WORKERS:-} --dist=loadfile ${ACCEPTANCE_COVERAGE_ARGS:-}"
timeout -k 30 1200 make run-acceptance || rc=$?
[ "${rc:-0}" -ne 124 ] || echo "::error::Test run timed out after 20 minutes (possible xdist hang)"
exit "${rc:-0}"
