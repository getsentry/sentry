#!/usr/bin/env python3
"""
Rewrites every `<file>.gz` under a directory from its uncompressed `<file>`.

The production build writes `.gz` copies of its assets for servers that serve
them precompressed. `sentry-cli sourcemaps inject` then rewrites the JS files
only, so this brings their `.gz` copies back in line.
"""

from __future__ import annotations

import argparse
import gzip
from collections.abc import Sequence
from pathlib import Path


def refresh_gzip(root: Path) -> int:
    refreshed = 0
    for compressed in sorted(root.rglob("*.gz")):
        source = compressed.with_suffix("")
        if not source.is_file():
            continue
        # mtime=0 keeps the output the same for the same input.
        compressed.write_bytes(gzip.compress(source.read_bytes(), compresslevel=9, mtime=0))
        refreshed += 1
    return refreshed


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args(argv)
    print(f"Refreshed {refresh_gzip(args.root)} .gz files under {args.root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
