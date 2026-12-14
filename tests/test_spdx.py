# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 John W. O'Grady
"""Every Python source file carries the SPDX licence and copyright lines.

jwogrady/logos CONVENTIONS.md §18: each source file in ``src/``, ``tools/``,
``tests/`` and ``benchmarks/`` starts (after an optional shebang or encoding
line) with the two SPDX lines below.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SOURCE_DIRS = ("src", "tools", "tests", "benchmarks")
HEADER = [
    "# SPDX-License-Identifier: AGPL-3.0-only",
    "# SPDX-FileCopyrightText: 2026 John W. O'Grady",
]
_PREAMBLE = re.compile(r"^#!|^#.*coding[:=]")


def _source_files() -> list[Path]:
    return sorted(p for d in SOURCE_DIRS for p in (ROOT / d).rglob("*.py"))


def _header_ok(path: Path) -> bool:
    lines = path.read_text(encoding="utf-8").splitlines()
    i = 0
    while i < len(lines) and i < 2 and _PREAMBLE.match(lines[i]):
        i += 1
    return lines[i : i + len(HEADER)] == HEADER


def test_source_files_found() -> None:
    assert len(_source_files()) > 0


@pytest.mark.parametrize(
    "path", _source_files(), ids=lambda p: str(p.relative_to(ROOT))
)
def test_spdx_header(path: Path) -> None:
    assert _header_ok(path), f"{path.relative_to(ROOT)} lacks the SPDX header"


def test_header_check_rejects_missing(tmp_path: Path) -> None:
    bare = tmp_path / "bare.py"
    bare.write_text('"""No header."""\n', encoding="utf-8")
    assert not _header_ok(bare)
    partial = tmp_path / "partial.py"
    partial.write_text(HEADER[0] + "\n", encoding="utf-8")
    assert not _header_ok(partial)
    shebang = tmp_path / "shebang.py"
    shebang.write_text("#!/usr/bin/env python3\n" + "\n".join(HEADER) + "\n")
    assert _header_ok(shebang)
