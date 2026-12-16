#!/bin/sh
# Installs the Chrome for Testing build that tools/chrome_for_testing.json
# pins, and its chromedriver. The selenium plugin runs that build, so CI and
# laptops test with the same Chrome.
set -eu

python3 tools/chrome_for_testing.py install
chrome=$(python3 tools/chrome_for_testing.py path chrome)
chromedriver=$(python3 tools/chrome_for_testing.py path chromedriver)

# The Ubuntu 26.04 packages of every library chrome and chromedriver link
# (readelf -d, NEEDED), plus fonts-liberation from the build's deb.deps so
# text renders. libc6 and libgcc-s1 are also linked but always installed.
install_chrome_libraries() {
  timeout -k 30 240 sudo apt-get update -qq || return
  timeout -k 30 240 sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
    fonts-liberation \
    libasound2t64 \
    libatk-bridge2.0-0t64 \
    libatk1.0-0t64 \
    libatspi2.0-0t64 \
    libcairo2 \
    libcups2t64 \
    libdbus-1-3 \
    libexpat1 \
    libgbm1 \
    libglib2.0-0t64 \
    libnspr4 \
    libnss3 \
    libpango-1.0-0 \
    libudev1 \
    libx11-6 \
    libxcb1 \
    libxcomposite1 \
    libxdamage1 \
    libxext6 \
    libxfixes3 \
    libxkbcommon0 \
    libxrandr2
}

# Chrome fails to start when a library it links is missing. The runner image
# has them today, so this only installs when needed.
if ! "$chrome" --version >/dev/null 2>&1; then
  attempt=1
  until install_chrome_libraries; do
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
