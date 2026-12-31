#!/usr/bin/env bash
# Locks closed issues and pull requests that had no activity for 15 days.
set -euo pipefail

cutoff=$(date -u -d '15 days ago' +%FT%TZ)

for kind in issues prs; do
  # One search page per kind and run. A backlog drains over the next runs.
  # The search index can lag, so skip threads that are already locked.
  numbers=$(gh search "$kind" --repo "$GITHUB_REPOSITORY" \
    is:closed is:unlocked "updated:<$cutoff" \
    --sort updated --limit 100 --json number,isLocked \
    --jq '.[] | select(.isLocked | not) | .number')

  for number in $numbers; do
    gh api -X PUT "repos/$GITHUB_REPOSITORY/issues/$number/lock"
    echo "Locked #$number"
    sleep 1 # Stay under GitHub's secondary rate limit.
  done
done
