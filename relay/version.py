"""Print the code version for the daily launcher.

History: the launcher used to do this with a `python -c` one-liner that embedded
`%~dp0` inside a raw string literal. cmd always expands %~dp0 with a trailing
backslash, so every run raised

    SyntaxError: unterminated string literal
        sys.path.insert(0, r'C:\\...\\new_subagent\\');

The launcher then took errorlevel 1, said "找不到 Python", and exited — before
ever reaching `python app.py --open`. Double-clicking the single entry point the
user was told to use therefore opened nothing at all.

A module invocation has nothing for cmd to expand, so this whole class of bug is
gone: `python -m relay.version`.
"""

from __future__ import annotations

import sys

from . import __version__


def main() -> int:
    print(f"  启动器代码版本: {__version__}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
