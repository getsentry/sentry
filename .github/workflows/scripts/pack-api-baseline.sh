#!/bin/sh
# Pack @sentry/api built from the base commit's API spec (BASELINE_SHA), for the
# export check in backend.yml's api client job.
#
#   pack-api-baseline.sh TARBALL
#
# Run it after the job packs the PR's own package, since this builds over it.
# Writes nothing when openapi-diff.sh finds no baseline, and the export check
# then compares with the latest npm release.
#
# Environment: the same as `openapi-diff.sh baseline`.
set -eu

tarball=$1
baseline=$(mktemp -d)
if ! .github/workflows/scripts/openapi-diff.sh baseline "$baseline/schemas"; then
  echo "No base commit API spec, so the export check compares with npm." >&2
  exit 0
fi
cp "$baseline/schemas/openapi-derefed.json" tests/apidocs/openapi-derefed.json
cp "$baseline/schemas/rpc_method_schema.json" .artifacts/rpc_method_schema.json
pnpm --filter @sentry/api run build
pnpm --filter @sentry/api pack --out "$tarball"
