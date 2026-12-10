#!/bin/sh
set -eu

script_dir=$(dirname "$0")
cd "$script_dir/.."

# shellcheck disable=SC2034
OLD_VERSION="$1"
NEW_VERSION="$2"

sed -i -e 's/^VERSION = .*$/VERSION = "'"$NEW_VERSION"'"/' src/sentry/__init__.py
# Craft's post-release bump runs in getsentry/publish's craft image, which has
# pip but no uv. Keep the version in step with .github/workflows/release.yml.
command -v uv >/dev/null || pip3 install --quiet --disable-pip-version-check uv==0.13.7
# Also updates sentry's own entry in uv.lock. --no-sync skips creating a venv.
uv version --no-sync "$NEW_VERSION"
# only bump this on tagged releases
case "$NEW_VERSION" in
*.dev0) ;;
*) sed -i -e 's/^SELF_HOSTED_STABLE_VERSION = .*/SELF_HOSTED_STABLE_VERSION = "'"$NEW_VERSION"'"/' src/sentry/conf/server.py ;;
esac

echo "New version: $NEW_VERSION"
