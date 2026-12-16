#!/bin/sh
# Installs the Chrome for Testing build that tools/chrome_for_testing.json
# pins, and its chromedriver. The selenium plugin runs that build, so CI and
# laptops test with the same Chrome.
set -eu

python3 tools/chrome_for_testing.py install
chrome=$(python3 tools/chrome_for_testing.py path chrome)
chromedriver=$(python3 tools/chrome_for_testing.py path chromedriver)

# Chrome fails to start when a shared library it links is missing. Images
# that ship Chrome already have them, so this only installs when needed.
if ! "$chrome" --version >/dev/null 2>&1; then
  attempt=1
  until timeout -k 30 240 pnpm --filter @sentry-internal/sentry-test exec playwright install-deps chromium; do
    if [ "$attempt" -ge 3 ]; then
      echo "Installing Chrome's system libraries failed after $attempt attempts" >&2
      exit 1
    fi
    attempt=$((attempt + 1))
    sleep 15
  done
fi

"$chrome" --version
"$chromedriver" --version
