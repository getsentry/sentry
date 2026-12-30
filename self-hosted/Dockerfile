# odiff comes from the odiff-bin package that package.json pins, as in backend CI's install-odiff.sh.
FROM ghcr.io/getsentry/image-mirror-library-python:3.13.18-slim-trixie AS odiff
ARG TARGETARCH
ADD --checksum=sha256:cf5a344223fdbbdd6367a08a412410a0c9e98fea65c9b14efbc745c42f054fb3 \
    https://registry.npmjs.org/odiff-bin/-/odiff-bin-4.3.8.tgz \
    /tmp/odiff-bin.tgz
RUN case "$TARGETARCH" in \
      amd64) binary=odiff-linux-x64 ;; \
      arm64) binary=odiff-linux-arm64 ;; \
      *) echo "no odiff binary for $TARGETARCH" >&2; exit 1 ;; \
    esac \
    && tar -xzf /tmp/odiff-bin.tgz -C /tmp --strip-components=2 "package/raw_binaries/$binary" \
    && install -m 755 "/tmp/$binary" /odiff

FROM ghcr.io/getsentry/image-mirror-library-python:3.13.18-slim-trixie AS application

LABEL maintainer="oss@sentry.io"
LABEL org.opencontainers.image.title="Sentry"
LABEL org.opencontainers.image.description="Sentry runtime image"
LABEL org.opencontainers.image.url="https://sentry.io/"
LABEL org.opencontainers.image.documentation="https://develop.sentry.dev/self-hosted/"
LABEL org.opencontainers.image.vendor="Functional Software, Inc."
LABEL org.opencontainers.image.authors="oss@sentry.io"

# add our user and group first to make sure their IDs get assigned consistently
RUN groupadd -r sentry --gid 999 && useradd -r -m -g sentry --uid 999 sentry

RUN : \
    && apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        libexpat1 \
        tini \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

COPY --from=odiff /odiff /usr/local/bin/odiff

WORKDIR /usr/src/sentry

ENV PATH="/.venv/bin:$PATH" UV_PROJECT_ENVIRONMENT=/.venv \
    PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    UV_COMPILE_BYTECODE=1 UV_NO_CACHE=1

COPY --from=ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f \
    /uv /usr/local/bin/uv

# We don't want uv-managed python, we want to use python from the image.
# We only want to use uv to manage dependencies.
# Keep pip in this venv: getsentry/self-hosted's sentry/Dockerfile and users'
# enhance-image.sh `pip install` plugins into it.
RUN python3 -m venv /.venv

ENV \
  # Sentry config params
  SENTRY_CONF=/etc/sentry \
  # grpcio>1.30.0 requires this, see requirements.txt for more detail.
  GRPC_POLL_STRATEGY=epoll1

# Install dependencies first to leverage Docker layer caching.
COPY uv.lock pyproject.toml .
RUN set -x \
  # --no-build: every locked dependency ships a wheel, so fail rather than
  # silently compile from source (the image has no compiler).
  && uv sync --locked --quiet --no-install-project --no-build \
  # Fully verify that the C extension is correctly installed, it unfortunately
  # requires a full check into maxminddb.extension.Reader
  && python -c 'import maxminddb.extension; maxminddb.extension.Reader' \
  && mkdir -p $SENTRY_CONF

COPY . .
RUN : \
    && uv pip install --python /.venv/bin/python --no-deps -e . \
    && python3 -m compileall -q src/ \
    && python3 -m sentry.build.dump_cli_commands > /sentry-commands.txt

COPY ./self-hosted/sentry.conf.py ./self-hosted/config.yml $SENTRY_CONF/
COPY ./self-hosted/docker_entrypoint.py /

RUN : double-check some built files are available \
    && test -f /usr/src/sentry/src/sentry/loader/_registry.json \
    && test -f /usr/src/sentry/src/sentry/integration-docs/python.json \
    && test -f /usr/src/sentry/src/sentry/static/sentry/dist/entrypoints/app.js \
    && python3 self-hosted/check_odiff.py \
    && sentry help

# Pre-create /data owned by sentry so fresh named volumes are initialized
# with the right ownership. This must happen before the VOLUME instruction.
RUN mkdir -p /data/files && chown -R sentry:sentry /data

USER sentry

EXPOSE 9000
VOLUME /data

ENTRYPOINT ["python3", "/docker_entrypoint.py"]
CMD ["run", "web"]

ARG SOURCE_COMMIT
ENV SENTRY_BUILD=${SOURCE_COMMIT:-unknown}
LABEL org.opencontainers.image.revision=$SOURCE_COMMIT
LABEL org.opencontainers.image.source="https://github.com/getsentry/sentry/tree/${SOURCE_COMMIT:-master}/"
LABEL org.opencontainers.image.licenses="https://github.com/getsentry/sentry/blob/${SOURCE_COMMIT:-master}/LICENSE"

FROM application AS distroless-prep
USER 0
# The distroless base has Python at /usr/bin, not /usr/local/bin.
RUN ln -sf /usr/bin/python3.13 /.venv/bin/python3

FROM us-docker.pkg.dev/sentryio/dhi-mirror/python:3.13.18-debian13 AS distroless

LABEL maintainer="oss@sentry.io"
LABEL org.opencontainers.image.title="Sentry"
LABEL org.opencontainers.image.description="Sentry runtime image (distroless)"
LABEL org.opencontainers.image.url="https://sentry.io/"
LABEL org.opencontainers.image.documentation="https://develop.sentry.dev/self-hosted/"
LABEL org.opencontainers.image.vendor="Functional Software, Inc."
LABEL org.opencontainers.image.authors="oss@sentry.io"

COPY --from=distroless-prep /etc/passwd /etc/group /etc/
COPY --from=distroless-prep /.venv /.venv
COPY --from=distroless-prep /usr/src/sentry /usr/src/sentry
COPY --from=distroless-prep /etc/sentry /etc/sentry
COPY --from=distroless-prep /usr/bin/tini-static /usr/bin/tini
COPY --from=distroless-prep /usr/local/bin/odiff /usr/local/bin/odiff
COPY --from=distroless-prep /docker_entrypoint.py /sentry-commands.txt /
COPY --from=distroless-prep --chown=999:999 /data /data

WORKDIR /usr/src/sentry

ENV PATH="/.venv/bin:$PATH" \
    SENTRY_CONF=/etc/sentry \
    GRPC_POLL_STRATEGY=epoll1

USER sentry

RUN ["sentry", "help"]

EXPOSE 9000
VOLUME /data

ENTRYPOINT ["python3", "/docker_entrypoint.py"]
CMD ["run", "web"]

ARG SOURCE_COMMIT
ENV SENTRY_BUILD=${SOURCE_COMMIT:-unknown}
LABEL org.opencontainers.image.revision=$SOURCE_COMMIT
LABEL org.opencontainers.image.source="https://github.com/getsentry/sentry/tree/${SOURCE_COMMIT:-master}/"
LABEL org.opencontainers.image.licenses="https://github.com/getsentry/sentry/blob/${SOURCE_COMMIT:-master}/LICENSE"

# Keep the regular image as the default build target.
FROM application
