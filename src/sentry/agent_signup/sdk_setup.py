"""SDK setup snippets returned with the sandbox DSN, so an agent can wire up errors in one step."""

from __future__ import annotations

from typing import TypedDict


class SdkSetup(TypedDict):
    sdk: str | None
    install: str | None
    code: str | None
    notes: str | None
    docs: str


_SNIPPETS: dict[str, tuple[str, str, str, str | None]] = {
    # platform: (sdk, install, code, notes)
    "python": (
        "sentry-sdk",
        "pip install sentry-sdk",
        'import sentry_sdk\n\nsentry_sdk.init(dsn="{dsn}")',
        "Call sentry_sdk.init() once, as early as possible. Unhandled exceptions are "
        "reported automatically; use sentry_sdk.capture_exception(exc) for handled ones.",
    ),
    "node": (
        "@sentry/node",
        "npm install @sentry/node",
        'const Sentry = require("@sentry/node");\n\nSentry.init({{ dsn: "{dsn}" }});',
        "Initialize Sentry before requiring any other module. In short-lived scripts, "
        "await Sentry.flush(2000) before exiting.",
    ),
    "javascript-react": (
        "@sentry/react",
        "npm install @sentry/react",
        'import * as Sentry from "@sentry/react";\n\nSentry.init({{ dsn: "{dsn}" }});',
        "Initialize Sentry before rendering the app.",
    ),
    "javascript": (
        "@sentry/browser",
        "npm install @sentry/browser",
        'import * as Sentry from "@sentry/browser";\n\nSentry.init({{ dsn: "{dsn}" }});',
        "Initialize Sentry before the rest of the app loads.",
    ),
    "go": (
        "sentry-go",
        "go get github.com/getsentry/sentry-go",
        'err := sentry.Init(sentry.ClientOptions{{Dsn: "{dsn}"}})\n'
        'if err != nil {{\n\tlog.Fatalf("sentry.Init: %s", err)\n}}\n'
        "defer sentry.Flush(2 * time.Second)",
        "Errors are not captured automatically; call sentry.CaptureException(err).",
    ),
    "ruby": (
        "sentry-ruby",
        "gem install sentry-ruby",
        'require "sentry-ruby"\n\nSentry.init do |config|\n  config.dsn = "{dsn}"\nend',
        None,
    ),
    "php": (
        "sentry/sentry",
        "composer require sentry/sentry",
        "\\Sentry\\init(['dsn' => '{dsn}']);",
        None,
    ),
    "java": (
        "io.sentry:sentry",
        "Add the io.sentry:sentry dependency (Maven or Gradle).",
        'Sentry.init(options -> {{\n    options.setDsn("{dsn}");\n}});',
        None,
    ),
}


def _docs_url(platform: str) -> str:
    base, _, framework = platform.partition("-")
    if base == "javascript" and framework:
        return f"https://docs.sentry.io/platforms/javascript/guides/{framework}/"
    if base in ("python", "node", "go", "ruby", "php", "java", "javascript"):
        return f"https://docs.sentry.io/platforms/{base}/"
    return "https://docs.sentry.io/platforms/"


def sdk_setup(platform: str | None, dsn: str) -> SdkSetup:
    platform = platform or "other"
    key = platform if platform in _SNIPPETS else platform.partition("-")[0]
    snippet = _SNIPPETS.get(key)
    if snippet is None:
        return {
            "sdk": None,
            "install": None,
            "code": None,
            "notes": None,
            "docs": _docs_url(platform),
        }
    sdk, install, code, notes = snippet
    return {
        "sdk": sdk,
        "install": install,
        "code": code.format(dsn=dsn),
        "notes": notes,
        "docs": _docs_url(platform),
    }
