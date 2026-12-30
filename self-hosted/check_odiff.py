"""Fail the image build if the installed odiff can report different images as a match.

See https://github.com/getsentry/self-hosted/issues/4653.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from PIL import Image

from sentry.utils import json

# odiff 4.3.2 missed a same-size difference in well under 1% of server requests,
# because its two decoder threads raced. Send enough requests to hit that.
SERVER_REQUESTS = 2000

CLI_PIXELS_DIFFER = 22


def check_version() -> None:
    package = json.loads((Path(__file__).parents[1] / "package.json").read_text())
    expected = package["devDependencies"]["odiff-bin"]
    # odiff prints its version to stderr.
    result = subprocess.run(("odiff", "--version"), check=True, capture_output=True, text=True)
    if result.stderr.split()[:2] != ["odiff", expected]:
        raise SystemExit(f"package.json pins odiff-bin {expected}, but found: {result.stderr}")


def check_server_mode(base: Path, compare: Path, output: Path) -> None:
    images = {"base": str(base), "compare": str(compare), "output": str(output)}
    requests = [json.dumps({"requestId": i, **images}) + "\n" for i in range(SERVER_REQUESTS)]
    result = subprocess.run(
        ("odiff", "--server"),
        input="".join(requests),
        check=True,
        stdout=subprocess.PIPE,
        text=True,
        timeout=120,
    )
    _ready, *responses = map(json.loads, result.stdout.splitlines())
    differs = sum(response.get("match") is False for response in responses)
    if differs != SERVER_REQUESTS:
        raise SystemExit(
            f"odiff --server saw a difference in {compare.name} "
            f"in only {differs} of {SERVER_REQUESTS} requests"
        )


def check_cli_mode(base: Path, compare: Path, output: Path) -> None:
    result = subprocess.run(("odiff", str(base), str(compare), str(output)), timeout=120)
    if result.returncode != CLI_PIXELS_DIFFER:
        raise SystemExit(f"odiff exited {result.returncode} for {compare.name}, which differs")


def main() -> None:
    check_version()
    with tempfile.TemporaryDirectory() as tmp:
        base, recolored, wider, output = (
            Path(tmp, name) for name in ("base.png", "recolored.png", "wider.png", "output.png")
        )
        Image.new("RGBA", (100, 100), "white").save(base)
        Image.new("RGBA", (100, 100), "black").save(recolored)
        Image.new("RGBA", (200, 100), "white").save(wider)

        for compare in (recolored, wider):
            check_server_mode(base, compare, output)
            check_cli_mode(base, compare, output)


if __name__ == "__main__":
    main()
