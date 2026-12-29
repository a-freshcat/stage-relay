"""The one daily entry point, in a form cmd.exe can actually parse.

The previous version of this file mixed Chinese text into `if`/`goto` lines. Under
`chcp 65001` cmd.exe mis-parses multi-byte text inside a parenthesised block and
inside `rem` lines that follow one, so the launcher failed with

    'not' is not recognized as an internal or external command
    '原因（代码不完整或依赖缺失）。' is not recognized ...

That is worse than a wrong message: `::`/`rem` comments and the `if not "%RC%"`
guard both stopped working, and the exit code became 9009.

So the shell script is now plain ASCII with no inline Chinese and no parenthesised
multi-line block, and every user-visible sentence lives in Python where the text
encoding is not a shell concern. Three steps, each with a real return code:

    python -m relay.version      -> who am I
    python app.py --open         -> open, or report that another version is serving
    python -m relay.switch       -> offered handover, verified before stopping

Usage:  python qa/make_launcher.py [--check]

`--check` only compares the file on disk with the generated text and exits
non-zero when they differ, so a hand edit that reintroduces Chinese into a block
is caught by the test suite instead of by the user.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LAUNCHER = ROOT / "启动 Stage Relay.cmd"

SHELL = r"""@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"
set "PYTHONUTF8=1"

echo.
echo ============================================================
echo   Stage Relay
echo ============================================================
echo.

if not exist "app.py" goto no_code
if not exist "relay\__init__.py" goto no_code

where python >nul 2>nul
if errorlevel 1 goto no_python

python -m relay.version
if errorlevel 1 goto bad_version

echo.
python app.py --open %*
set "RC=%ERRORLEVEL%"
if "%RC%"=="3" goto handover
if "%RC%"=="0" goto done
goto failed

:handover
python -m relay.switch --port 4318
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" goto failed
goto done

:no_code
python -m relay.messages no_code
goto stop_1

:no_python
python -m relay.messages no_python
goto stop_1

:bad_version
python -m relay.messages bad_version
goto stop_1

:failed
python -m relay.messages failed "%RC%"

:stop_1
pause
endlocal & exit /b 1

:done
endlocal & exit /b 0
"""


def generated() -> str:
    # cmd.exe wants CRLF; a lone LF makes `goto` labels inside blocks unreliable.
    return SHELL.replace("\n", "\r\n")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()

    text = generated()
    if args.check:
        # Read without newline translation, or the CRLF comparison is meaningless.
        current = (LAUNCHER.read_text(encoding="utf-8", newline="")
                   if LAUNCHER.is_file() else "")
        if current != text:
            print("launcher differs from the generated form:")
            for index, (want, have) in enumerate(
                zip(text.splitlines(), current.splitlines()), 1
            ):
                if want != have:
                    print(f"  line {index}\n    want: {want!r}\n    have: {have!r}")
                    break
            print("run: python qa/make_launcher.py --write")
            return 1
        print("launcher matches")
        return 0

    if args.write:
        LAUNCHER.write_text(text, encoding="utf-8", newline="")
        print(f"wrote {LAUNCHER.name} ({len(text.encode())} bytes)")
        return 0

    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
