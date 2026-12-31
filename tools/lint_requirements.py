from __future__ import annotations

import argparse
import tomllib
from collections.abc import Sequence

ALLOWED_REGISTRIES = frozenset(
    (
        "https://sfw.security.sentry.io/pypi/simple",
        "https://pypi.devinfra.sentry.io/simple",
    )
)


def main(argv: Sequence[str] | None = None) -> int:
    """
    We cannot have non-specifier requirements if we want to publish to PyPI
    due to security concerns. This check ensures we don't have/add any URL/VCS
    dependencies in the base requirements file.

    Images install with `uv sync --no-build`, so every package must also lock
    at least one wheel.
    """
    parser = argparse.ArgumentParser()
    parser.add_argument("filenames", nargs="*")
    args = parser.parse_args(argv)

    for filename in args.filenames:
        with open(filename, "rb") as f:
            lockfile = tomllib.load(f)
            for package in lockfile["package"]:
                if package["name"] == "sentry":
                    continue

                # non-specifier requirements won't have registry as a source
                if package["source"].get("registry", "") not in ALLOWED_REGISTRIES:
                    raise SystemExit(
                        f"""
The specifier for package {package["name"]} in {filename} isn't allowed:

Dependencies must come from https://sfw.security.sentry.io/pypi/simple, or
from internal pypi for the packages pinned to it in [tool.uv.sources].

You also cannot use non-specifier requirements.
See PEP440: https://www.python.org/dev/peps/pep-0440/#direct-references"""
                    )

                if not package.get("wheels"):
                    raise SystemExit(
                        f"""
Package {package["name"]}=={package["version"]} in {filename} has no wheels.

Pin it to internal pypi in [tool.uv.sources] and build its wheels in
https://github.com/getsentry/pypi."""
                    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
