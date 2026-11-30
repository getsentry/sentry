from __future__ import annotations

import argparse
import tomllib
from collections.abc import Sequence

INTERNAL_PYPI = "https://pypi.devinfra.sentry.io/simple"
PUBLIC_PYPI = "https://sfw.security.sentry.io/pypi/simple"

# Packages that may come from public PyPI (through the sfw mirror) instead of
# internal pypi. Each one must also be pinned to the sfw index in
# [tool.uv.sources] in pyproject.toml.
PUBLIC_PYPI_PACKAGES = frozenset(("sentry-protos",))


def main(argv: Sequence[str] | None = None) -> int:
    """
    We cannot have non-specifier requirements if we want to publish to PyPI
    due to security concerns. This check ensures we don't have/add any URL/VCS
    dependencies in the base requirements file.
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

                allowed = {INTERNAL_PYPI}
                if package["name"] in PUBLIC_PYPI_PACKAGES:
                    allowed.add(PUBLIC_PYPI)

                # non-specifier requirements won't have registry as a source
                if package["source"].get("registry", "") not in allowed:
                    raise SystemExit(
                        f"""
The specifier for package {package["name"]} in {filename} isn't allowed:

You cannot use dependencies that are not on internal pypi.

You also cannot use non-specifier requirements.
See PEP440: https://www.python.org/dev/peps/pep-0440/#direct-references"""
                    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
