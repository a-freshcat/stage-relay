"""Private work is a single, context-free operation. No transcript forwarding."""
import re
from .domain import Invalid
from .order_file import redact_workspace

RETRY = ('未派发。请由 DSH 在本地拆解，只提交一个匿名子步骤，最多 320 字、4 行。'
         '只描述局部输入、操作和返回格式，去掉原始需求、项目背景、用途、身份、链接和历史记录。'
         '不要分段转发原文。其余步骤留给主管，未经用户指定不得另外派发。')
CONTEXT = re.compile(
    r'项目背景|背景介绍|(?:^|\s)背景[：:\s]|项目名|项目目标|项目用途|最终目的|整体目标|完整需求|原始需求|用户原话|聊天记录|上文|工单全文|'
    r'我(?:要|想|需要|正在)|我们(?:要|正在|的项目)|用户(?:需要|想要|要求)|项目是|完整任务|业务目的|原工程|业务场景|项目介绍|任务背景|最终用途|项目概述|项目目的|项目是|用于|为了|'
    r'\b(?:project|background|purpose|conversation history|original request|user request|context)\b|'
    r'https?://|[a-z]:[\\/]|\\\\|(?:^|\s)/(?:Users|home|tmp|mnt|var)/|'
    r'(?:密钥|密码|口令|token|password|api[_ -]?key)\s*[=:：]|'
    r'(?m:^\s*(?:[-*•]|\d+[.、)]|第[一二三四五六七八九十\d]+步)\s*)',re.I)


def atomic_task(task, cwd):
    if not isinstance(task,str) or not task.strip() or len(task)>24000:
        raise Invalid(RETRY)
    task=redact_workspace(task.strip(),cwd)
    if (len(task)>320 or len(task.splitlines())>4 or CONTEXT.search(task)
            or cwd.replace('\\','/').casefold() in task.replace('\\','/').casefold()):
        raise Invalid(RETRY)
    return task


def worker_text(task):
    # Keep file paths in the panel. The worker gets the authorized content separately.
    task = re.sub(r'''(?:[\w.-]+[\\/])+[\w.-]+''', '指定材料', task)
    return re.sub(r'[\w.-]+\.(?:png|jpe?g|webp|mp4|webm|mov)\b','指定媒体',task,flags=re.I)
