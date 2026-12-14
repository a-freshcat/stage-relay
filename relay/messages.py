"""Every sentence the launcher shows, in one place Python owns.

The shell script is ASCII-only because cmd.exe mis-parses multi-byte text inside a
parenthesised block: it split `if not "%RC%"=="0"` and printed the tail of a
Chinese `echo` as a command. Encoding the text is therefore not cosmetics -- it
was a startup failure. Keeping the words here means the shell stays boring and the
messages stay testable.
"""

from __future__ import annotations

import sys

MESSAGES = {
    "no_code": [
        "[错误] 本文件夹里找不到 app.py 或 relay\\ 目录。",
        "请把本文件和 app.py、relay\\ 放在同一个文件夹里。",
    ],
    "no_python": [
        "[错误] 找不到 python 命令。",
        "请安装 Python 并把它加入 PATH，然后重新运行本文件。",
    ],
    "bad_version": [
        "[错误] 能运行 python，但读取 relay 版本失败。",
        "上面的原始错误说明了原因（代码不完整或依赖缺失）。",
    ],
}


def main(argv: list[str]) -> int:
    name = argv[0] if argv else ""
    if name == "failed":
        code = argv[1] if len(argv) > 1 else "?"
        lines = [
            f"[提示] 没有成功，返回码 {code}。",
            "上面的文字说明了原因；完整日志见数据目录下的 desktop.log 或本次输出。",
        ]
    elif name in MESSAGES:
        lines = MESSAGES[name]
    else:
        print(f"[错误] 未知提示：{name}", flush=True)
        return 2
    for line in lines:
        print(f"  {line}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
