#!/bin/sh
# Compare a pull request's API schemas with the ones on master where it
# branched off. Used by .github/workflows/openapi-diff.yml and
# `make diff-api-docs`.
#
#   openapi-diff.sh baseline DIR
#       Write the merge-base's openapi-derefed.json and rpc_method_schema.json
#       to DIR, a one-line description of where they came from to
#       DIR/source.txt, and which source it was (build, artifact or release)
#       to DIR/kind. Tries, in order:
#         1. with BUILD_BASELINE=1 (CI), building them from the merge-base's
#            code, which is exact even when the PR is stacked on another
#            branch;
#         2. the `api-schemas` artifact of the openapi workflow run for the
#            merge-base, or for the closest earlier master commit that has one;
#         3. the newest `api@` GitHub release.
#       With BASE_SHA and HEAD_SHA set (CI), the merge-base comes from the
#       GitHub API. Otherwise it is `git merge-base origin/master HEAD`.
#       BASELINE_SHA names the commit to use in its place. A baseline built
#       from the merge-base also writes its sha to DIR/merge_base.
#   openapi-diff.sh pr-diff DIR
#       Write the .py diff since DIR/merge_base to DIR/pr_py.diff. Nothing
#       when the baseline wasn't built.
#   openapi-diff.sh changelog BASE_SPEC PR_SPEC
#       Write an oasdiff changelog as Markdown to $GITHUB_STEP_SUMMARY, or to
#       stdout when that is unset. Never fails the build: a missing baseline
#       or an oasdiff error becomes a note in the summary.
#   openapi-diff.sh rpc-breaking BASE_SCHEMA PR_SCHEMA
#       Fail on RPC method schema changes that break callers.
#
# Environment: GH_TOKEN (or a logged-in gh), GITHUB_REPOSITORY (defaults to
# getsentry/sentry), BASE_SHA and HEAD_SHA (optional), BASELINE_SHA (optional),
# BUILD_BASELINE (optional).
set -eu

repo=${GITHUB_REPOSITORY:-getsentry/sentry}
artifact=api-schemas
oasdiff_image=ghcr.io/getsentry/image-mirror-tufin-oasdiff:v1.33.0
# Where `make build-api-docs` and `make build-rpc-schema` write the schemas, and
# the names a baseline keeps them under.
api_spec=tests/apidocs/openapi-derefed.json
rpc_schema=.artifacts/rpc_method_schema.json
api_spec_name=${api_spec##*/}
rpc_schema_name=${rpc_schema##*/}
# How many master commits before the merge-base to search for an artifact.
# Every commit that can change the schemas uploads one.
max_commits=30
# GitHub rejects step summaries over 1 MiB.
max_summary_bytes=900000

merge_base() {
  if [ -n "${BASELINE_SHA:-}" ]; then
    printf '%s\n' "$BASELINE_SHA"
  elif [ -n "${BASE_SHA:-}" ] && [ -n "${HEAD_SHA:-}" ]; then
    timeout 60 gh api "repos/$repo/compare/$BASE_SHA...$HEAD_SHA" --jq .merge_base_commit.sha
  else
    git merge-base origin/master HEAD
  fi
}

# Build the merge-base's schemas from its own code. CI only, since it checks the merge-base
# out over the working tree, then checks the PR head and its schemas back out
from_build() {
  dest=$1
  if [ "${BUILD_BASELINE:-}" != 1 ]; then
    return 1
  fi
  mb=$(merge_base) || return 1
  head=$(git rev-parse HEAD) || return 1
  # the PR's own schemas, which the merge-base's build writes over
  saved=$(mktemp -d) || return 1
  cp "$api_spec" "$rpc_schema" "$saved/" || return 1
  timeout 300 git fetch --quiet --no-tags --depth=1 origin "$mb" || return 1
  git checkout --quiet --force --detach "$mb" || return 1
  built=0
  if timeout 900 make build-api-docs >&2 && timeout 300 make build-rpc-schema >&2; then
    cp "$api_spec" "$rpc_schema" "$dest/" && built=1
  fi
  # the jobs after this one upload the PR's schemas, so this can't fall through to the next
  # source with the merge-base still checked out
  git checkout --quiet --force --detach "$head" || exit 1
  cp "$saved/$api_spec_name" "$api_spec" || exit 1
  cp "$saved/$rpc_schema_name" "$rpc_schema" || exit 1
  rm -rf "$saved"
  if [ "$built" != 1 ]; then
    echo "The merge-base $mb didn't build." >&2
    return 1
  fi
  printf 'the merge-base %s, built from its code\n' "$mb" > "$dest/source.txt"
  printf 'build\n' > "$dest/kind"
  printf '%s\n' "$mb" > "$dest/merge_base"
}

# from_build already fetched the merge-base, and the PR head is checked out.
# only src/, since tests that read the field would match too
pr_diff() {
  if [ ! -f "$1/merge_base" ]; then
    return 0
  fi
  mb=$(cat "$1/merge_base")
  # all or nothing, so a cut-off diff can't link the wrong line
  git diff --unified=0 --no-color --no-ext-diff "$mb" HEAD -- 'src/*.py' > "$1/pr_py.diff.partial"
  mv "$1/pr_py.diff.partial" "$1/pr_py.diff"
}

# Print the id of the `api-schemas` artifact uploaded for a master commit, or
# nothing when that commit's openapi run did not upload one.
artifact_for_commit() {
  run_ids=$(timeout 60 gh api \
    "repos/$repo/actions/workflows/openapi.yml/runs?head_sha=$1&event=push&status=success" \
    --jq '.workflow_runs[].id') || return 1
  for run_id in $run_ids; do
    artifact_id=$(timeout 60 gh api "repos/$repo/actions/runs/$run_id/artifacts?name=$artifact" \
      --jq '[.artifacts[] | select(.expired | not)][0].id // empty') || return 1
    if [ -n "$artifact_id" ]; then
      printf '%s\n' "$artifact_id"
      return 0
    fi
  done
}

from_artifact() {
  dest=$1
  mb=$(merge_base) || return 1
  commits=$(timeout 60 gh api "repos/$repo/commits?sha=$mb&per_page=$max_commits" --jq '.[].sha') || return 1
  for sha in $commits; do
    artifact_id=$(artifact_for_commit "$sha") || return 1
    if [ -n "$artifact_id" ]; then
      zip="$dest/$artifact.zip"
      timeout 300 gh api "repos/$repo/actions/artifacts/$artifact_id/zip" > "$zip" || return 1
      unzip -o -q "$zip" -d "$dest/artifact" || return 1
      # The files keep their repository paths, which differ between versions
      # of the openapi workflow, so look them up by name.
      for name in "$api_spec_name" "$rpc_schema_name"; do
        file=$(find "$dest/artifact" -type f -name "$name") || return 1
        if [ -z "$file" ]; then
          echo "The $artifact artifact for $sha has no $name." >&2
          return 1
        fi
        mv "$file" "$dest/$name" || return 1
      done
      rm -r "$zip" "$dest/artifact"
      printf 'the openapi workflow artifact for %s (merge-base %s)\n' "$sha" "$mb" > "$dest/source.txt"
      printf 'artifact\n' > "$dest/kind"
      return 0
    fi
  done
  echo "No $artifact artifact for the $max_commits master commits up to the merge-base $mb." >&2
  return 1
}

from_release() {
  dest=$1
  tag=$(timeout 60 gh api "repos/$repo/releases?per_page=100" \
    --jq '[.[] | select(.tag_name | startswith("api@"))][0].tag_name // empty') || return 1
  if [ -z "$tag" ]; then
    echo "No api@ release yet." >&2
    return 1
  fi
  timeout 300 gh release download "$tag" --repo "$repo" --dir "$dest" --clobber \
    --pattern "$api_spec_name" --pattern "$rpc_schema_name" || return 1
  printf 'the %s release, which can be newer than the merge-base\n' "$tag" > "$dest/source.txt"
  printf 'release\n' > "$dest/kind"
}

baseline() {
  out=$1
  # Each source starts from an empty directory, so a source that fails
  # halfway leaves nothing behind for the next one.
  work="$out.partial"
  for source in from_build from_artifact from_release; do
    rm -rf "$work"
    mkdir -p "$work"
    if "$source" "$work"; then
      rm -rf "$out"
      mv "$work" "$out"
      description=$(cat "$out/source.txt")
      echo "Baseline: $description"
      return 0
    fi
    echo "$source found no baseline, trying the next source." >&2
  done
  rm -rf "$work"
  echo "::error::Found no baseline API schemas."
  return 1
}

oasdiff() {
  docker run --rm -v "$PWD:$PWD" -w "$PWD" "$oasdiff_image" "$@"
}

changelog() {
  summary=${GITHUB_STEP_SUMMARY:-/dev/stdout}
  description=$(cat "$(dirname "$1")/source.txt" 2>/dev/null) || description='an unknown baseline'
  {
    echo '## Public API changes'
    echo
    if [ ! -f "$1" ]; then
      echo 'There is no baseline spec to compare with; see the build job log.'
    elif ! report=$(oasdiff changelog "$1" "$2" --format markdown); then
      echo 'oasdiff could not compare the specs; see this job log.'
    else
      echo "Compared with $description."
      echo
      if [ "${#report}" -gt "$max_summary_bytes" ]; then
        printf '%s\n' "$report" | head -c "$max_summary_bytes"
        echo
        echo "The changelog is cut off here; run \`make diff-api-docs\` for the rest."
      else
        printf '%s\n' "$report"
      fi
    fi
  } >> "$summary"
}

rpc_breaking() {
  oasdiff breaking "$1" "$2" --fail-on WARN --format githubactions
}

command=${1:-}
case $command in
  baseline) baseline "$2" ;;
  pr-diff) pr_diff "$2" ;;
  changelog) changelog "$2" "$3" ;;
  rpc-breaking) rpc_breaking "$2" "$3" ;;
  *)
    echo "usage: $0 baseline DIR | pr-diff DIR | changelog BASE_SPEC PR_SPEC | rpc-breaking BASE_SCHEMA PR_SCHEMA" >&2
    exit 2
    ;;
esac
