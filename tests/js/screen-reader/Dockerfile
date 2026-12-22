# Runs the flows with Orca on machines that are not Ubuntu 26.04. From this directory:
#   ../../../node_modules/.bin/rsbuild build
#   docker build -t screen-reader-flows .
#   docker run --init --rm -v "$PWD":/srv/flows/src screen-reader-flows [--update-snapshots]
FROM ubuntu:26.04
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y curl ca-certificates xz-utils speech-dispatcher
RUN curl -fsSL "https://nodejs.org/dist/v26.7.0/node-v26.7.0-linux-$(dpkg --print-architecture | sed s/amd64/x64/).tar.xz" \
  | tar xJ -C /usr/local --strip-components=1
# Guidepup picks its Orca build by kernel version, but a container reports the
# kernel of its host. Report the one Ubuntu 26.04 ships with.
RUN echo 'require("node:os").release = () => "7.0.0";' > /opt/kernel7.cjs
ENV NODE_OPTIONS="--require /opt/kernel7.cjs" GNOME_ACCESSIBILITY=1
WORKDIR /srv/flows
RUN echo '{"type": "module"}' > package.json \
  && npm install @playwright/test@1.64.1 @guidepup/playwright@0.22.0 @guidepup/guidepup@0.41.1 @guidepup/setup@0.30.0 \
  && npx @guidepup/setup setup && npx @guidepup/setup install \
  && npx playwright install --with-deps firefox
# The browser and the screen reader must share one session bus.
ENTRYPOINT ["xvfb-run", "-a", "-s", "-screen 0 1280x900x24", "dbus-run-session", "--", \
  "npx", "playwright", "test", "-c", "src/playwright.config.ts"]
