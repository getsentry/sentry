from __future__ import annotations

import gzip
from pathlib import Path

from refresh_gzip import main


def test_rewrites_gz_from_the_uncompressed_file(tmp_path: Path) -> None:
    chunk = tmp_path / "chunks" / "app.js"
    chunk.parent.mkdir()
    chunk.write_text("// injected")
    chunk.with_name("app.js.gz").write_bytes(gzip.compress(b"// stale"))

    assert main([str(tmp_path)]) == 0

    assert gzip.decompress(chunk.with_name("app.js.gz").read_bytes()) == b"// injected"


def test_leaves_gz_without_an_uncompressed_file(tmp_path: Path) -> None:
    orphan = tmp_path / "archive.tar.gz"
    orphan.write_bytes(b"not regenerated")

    assert main([str(tmp_path)]) == 0

    assert orphan.read_bytes() == b"not regenerated"
