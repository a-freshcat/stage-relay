"""Private work is a single, context-free operation. No transcript forwarding."""
import re
from .domain import Invalid
from .order_file import redact_workspace

RETRY = ('未派发。请由 DSH 在本地拆解，只提交一个匿名子步骤，最多 320 字、4 行。'
         '只描述局部输入、操作和返回格式，去掉原始需求、项目背景、用途、身份、链接和历史记录。'
         '不要分段转发原文。其余步骤留给主管，未经用户指定不得另外派发。')

CONTEXT_RULES = (
    (
        "context_leak",
        "包含项目背景、用途或历史上下文表述",
        re.compile(
            r'项目背景|背景介绍|(?:^|\s)背景[：:\s]|项目名|项目目标|项目用途|最终目的|整体目标|完整需求|原始需求|用户原话|聊天记录|上文|工单全文|'
            r'我(?:要|想|需要|正在)|我们(?:要|正在|的项目)|用户(?:需要|想要|要求)|项目是|完整任务|业务目的|原工程|业务场景|项目介绍|任务背景|最终用途|项目概述|项目目的|用于|为了|'
            r'\b(?:project|background|purpose|conversation history|original request|user request|context)\b',
            re.I,
        ),
    ),
    (
        "url_or_path",
        "包含网址或本机绝对路径",
        re.compile(r'https?://[^\s]*|[a-z]:[\\/][^\s]*|\\\\[^\s]*|(?:^|\s)/(?:Users|home|tmp|mnt|var)/[^\s]*', re.I),
    ),
    (
        "credential",
        "疑似密钥、口令或凭据字段",
        re.compile(r'(?:密钥|密码|口令|token|password|api[_ -]?key)\s*[=:：]', re.I),
    ),
    (
        "multi_step_list",
        "包含多步编号或列表（请拆成单个步骤）",
        re.compile(r'(?m:^\s*(?:[-*•]|\d+[.、)]|第[一二三四五六七八九十\d]+步)\s*)', re.I),
    ),
)

CONTEXT = re.compile('|'.join(f'(?:{pat.pattern})' for _, _, pat in CONTEXT_RULES), re.I)


def inspect_task(task, cwd):
    """Inspect a private order task and return structured rule hits for panel display."""
    if not isinstance(task, str) or not task.strip():
        return {
            "ok": False, "chars": 0, "max_chars": 320, "lines": 0, "max_lines": 4,
            "issues": [{"code": "empty", "label": "工单正文为空", "matches": []}],
            "highlights": [],
        }
    if len(task) > 24000:
        return {
            "ok": False, "chars": len(task), "max_chars": 320, "lines": len(task.splitlines()), "max_lines": 4,
            "issues": [{"code": "too_long", "label": f"正文过长（当前 {len(task)} 字，上限 320 字）", "matches": []}],
            "highlights": [],
        }
    redacted = redact_workspace(task.strip(), cwd or "")
    chars = len(redacted)
    lines = len(redacted.splitlines())
    issues = []
    highlights = []
    if chars > 320:
        issues.append({"code": "too_long", "label": f"超过 320 字上限（当前 {chars} 字）", "matches": []})
    if lines > 4:
        issues.append({"code": "too_many_lines", "label": f"超过 4 行上限（当前 {lines} 行）", "matches": []})
    norm_cwd = (cwd or "").replace("\\", "/").casefold()
    if norm_cwd and norm_cwd in redacted.replace("\\", "/").casefold():
        issues.append({"code": "workspace_path", "label": "包含本机工作区路径", "matches": [cwd]})
        highlights.append(cwd)
    for code, label, pat in CONTEXT_RULES:
        found = []
        for match in pat.finditer(redacted):
            frag = match.group(0).strip()
            if frag and frag not in found:
                found.append(frag)
                if frag not in highlights:
                    highlights.append(frag)
            if len(found) >= 6:
                break
        if found:
            issues.append({"code": code, "label": label, "matches": found})
    highlights.sort(key=len, reverse=True)
    return {
        "ok": not issues,
        "chars": chars,
        "max_chars": 320,
        "lines": lines,
        "max_lines": 4,
        "issues": issues,
        "highlights": highlights[:12],
    }


def atomic_task(task, cwd):
    if not isinstance(task, str) or not task.strip() or len(task) > 24000:
        raise Invalid(RETRY)
    redacted = redact_workspace(task.strip(), cwd)
    if (len(redacted) > 320 or len(redacted.splitlines()) > 4 or CONTEXT.search(redacted)
            or (cwd and cwd.replace('\\', '/').casefold() in redacted.replace('\\', '/').casefold())):
        raise Invalid(RETRY)
    return redacted


def worker_text(task):
    # Keep file paths in the panel. The worker gets the authorized content separately.
    task = re.sub(r'''(?:[\w.-]+[\\/])+[\w.-]+''', '指定材料', task)
    return re.sub(r'[\w.-]+\.(?:png|jpe?g|webp|mp4|webm|mov)\b', '指定媒体', task, flags=re.I)
