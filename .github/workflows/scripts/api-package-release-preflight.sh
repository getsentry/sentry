#!/bin/sh
# Decides whether openapi.yml releases @sentry/api from HEAD, a master commit
# whose spec files are in SPEC_DIR. To release, writes the version bump for
# craft to $GITHUB_OUTPUT as version=<bump>. To skip, writes nothing.
#
# The release-branch and tag checks follow getsentry/sentry-api-schema#137's
# release-preflight.sh, so a burst of merges releases once and nothing that
# lands while a release is pending is left unreleased.
#
# Environment:
#   SPEC_DIR           The package's spec/ files built from HEAD.
#   GH_TOKEN           A token that can read this repository's releases.
#   GITHUB_REPOSITORY  Set by GitHub Actions.
#   GITHUB_OUTPUT      Set by GitHub Actions.
set -eu

package_dir=static/packages/api
tag_prefix=api@

skip() {
  printf '::notice::%s\n' "$1"
  exit 0
}

if [ ! -f "$SPEC_DIR/openapi-derefed.json" ]; then
  printf '::error::%s has no openapi-derefed.json.\n' "$SPEC_DIR"
  exit 1
fi

# Craft refuses to cut a release while one is pending. When that release
# merges into master, the run for the merge releases whatever landed meanwhile.
branches=$(timeout 60 git ls-remote --heads origin "refs/heads/${tag_prefix%@}/release/*")

# Fetch the tags after listing the branches. A release tags its commit before
# its branch merges and goes away, so a release whose branch is already gone
# has its tag here. The checkout's tags can predate a release that finished
# while this run waited, and trusting them cuts that version a second time.
timeout 120 git fetch --quiet --force --tags origin

# A branch whose version is tagged on another commit is a duplicate prepare
# that never published, and it would block every later release. A branch
# whose tag is on its own head is a release that is still merging.
pending=''
while read -r sha ref; do
  [ -n "$ref" ] || continue
  tag="$tag_prefix${ref#"refs/heads/${tag_prefix%@}/release/"}"
  if tagged=$(git rev-parse --verify --quiet "refs/tags/$tag^{commit}") && [ "$tagged" != "$sha" ]; then
    printf '::notice::Deleting %s: %s is already released from %s.\n' "$ref" "$tag" "$tagged"
    timeout 60 git push --quiet origin --delete "$ref" </dev/null
  else
    pending="$pending $ref"
  fi
done <<BRANCHES
$branches
BRANCHES
if [ -n "$pending" ]; then
  skip "A release is still pending:$pending"
fi

# Automatic releases start after a person cuts the first one from here.
if ! base=$(git describe --tags --abbrev=0 --match "$tag_prefix*" 2>/dev/null); then
  skip "No $tag_prefix release yet. Cut the first one with the Release workflow."
fi

# Craft takes the next version from the latest tag in HEAD's history. A newer
# tag outside it means HEAD predates that release, and the run for that
# release's merge covers this commit. The suffix setting sorts a prerelease
# such as 2.6.0-rc.0 before 2.6.0.
tags=$(git -c versionsort.suffix=- tag --list "$tag_prefix*" --sort=-version:refname)
newest=${tags%%[[:space:]]*}
if [ "$newest" != "$base" ]; then
  skip "HEAD predates release $newest."
fi

# A bump of a prerelease promotes it: minor turns 3.0.0-rc.0 into 3.0.0. So
# while a prerelease is the latest, people cut the next release by hand.
case "$base" in
  *-*) skip "The latest release, $base, is a prerelease. Cut the next one with the Release workflow." ;;
esac

released=$(mktemp -d)
trap 'rm -rf "$released"' EXIT
trap 'exit 1' INT TERM
# The last release's GitHub release has the spec files it was built from as
# assets. Craft's github target attaches them before craft merges the release
# branch, so a run for that merge sees them. A release without them cannot be
# compared, and treating every file as changed would cut a release for nothing.
json_assets=$(timeout 60 gh release view "$base" --repo "$GITHUB_REPOSITORY" \
  --json assets --jq '[.assets[].name | select(endswith(".json"))] | length')
if [ "$json_assets" -eq 0 ]; then
  printf '::error::Release %s has no spec files attached to compare with.\n' "$base"
  exit 1
fi
timeout 300 gh release download "$base" --repo "$GITHUB_REPOSITORY" \
  --pattern '*.json' --dir "$released"

spec_changed=false
rpc_changed=false
# The API ownership stats ship as a release asset for ad-hoc use, but nothing
# reads them on a schedule, so a change to them alone does not cut a release.
# They refresh with the next spec or package release.
for name in openapi-derefed.json rpc_method_schema.json; do
  # cmp exits 1 when the files differ and 2 when the release lacks the file.
  if ! cmp -s "$SPEC_DIR/$name" "$released/$name"; then
    if [ "$name" = openapi-derefed.json ]; then
      spec_changed=true
    else
      rpc_changed=true
    fi
  fi
done

if git diff --quiet "$base" HEAD -- "$package_dir"; then
  package_changed=false
else
  status=$?
  if [ "$status" -ne 1 ]; then
    exit "$status"
  fi
  package_changed=true
fi

# Spec updates are minor releases, as they were in sentry-api-schema, unless a
# breaking change since the last release makes them a major: a minor must not
# remove exports. Package changes take craft's bump from their commits. RPC
# schema changes alone are patches.
if [ "$spec_changed" = true ]; then
  head=$(git rev-parse HEAD)
  breaking=$(timeout 120 node "$package_dir/test/consumers/pending-major.mjs" "$base" "$head")
  if [ -n "$breaking" ]; then
    printf '::notice::Breaking changes since %s make this a major.\n' "$base"
    printf '%s\n' "$breaking"
    bump='major'
  else
    bump='minor'
  fi
elif [ "$package_changed" = true ]; then
  bump='auto'
elif [ "$rpc_changed" = true ]; then
  bump='patch'
else
  skip "Nothing changed since $base."
fi
printf '::notice::Releasing a %s bump on %s.\n' "$bump" "$base"
printf 'version=%s\n' "$bump" >>"$GITHUB_OUTPUT"
