"""Google Antigravity CLI transport, only for explicitly selected private orders."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import subprocess
import time

from .domain import Invalid

PREFIX = 'agy:'
# Internal reasoning/planning only. Never accept file, command, browser, MCP,
# subagent or unknown tool events under the private order contract.
PLAN_TOOLS = frozenset({'task_boundary', 'update_plan', 'todo_write', 'think'})
FILE_NAME = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}\Z')
FILE_TYPES = frozenset({'.patch', '.diff', '.py', '.js', '.mjs', '.ts', '.css', '.html',
                        '.json', '.md', '.txt', '.toml', '.yaml', '.yml', '.sql'})
WINDOWS_DEVICES = frozenset({'CON', 'PRN', 'AUX', 'NUL', *(f'COM{i}' for i in range(1, 10)),
                             *(f'LPT{i}' for i in range(1, 10))})
SCHEMA = {'type': 'object', 'required': ['answer', 'artifacts'], 'properties': {
    'answer': {'type': 'string'},
    'artifacts': {'type': 'array', 'items': {'type': 'object', 'required': ['name', 'content'],
        'properties': {'name': {'type': 'string'}, 'content': {'type': 'string'}}}},
}}

@dataclass(frozen=True)
class Delivery:
    answer: str
    artifacts: tuple

    def for_supervisor(self):
        # DSH does not need file tools or paths to read the submitted content.
        return self.answer + ''.join(
            '\n\n产物：' + a['name'] + '\n' + a['content'] for a in self.artifacts)


def _delivery(payload):
    if not isinstance(payload, dict):
        raise Invalid('agy 未返回可校验的结构化交付。')
    answer, files = payload.get('answer'), payload.get('artifacts')
    if not isinstance(answer, str) or not answer.strip() or not isinstance(files, list) or len(files) > 8:
        raise Invalid('agy 的回执或产物清单不符合工单格式。')
    artifacts, names = [], set()
    size = len(answer.encode('utf-8'))
    for item in files:
        if not isinstance(item, dict):
            raise Invalid('agy 返回了无效产物。')
        name, body = item.get('name'), item.get('content')
        if (not isinstance(name, str) or not FILE_NAME.fullmatch(name)
                or Path(name).suffix.lower() not in FILE_TYPES or '..' in name
                or name.split('.')[0].upper() in WINDOWS_DEVICES
                or name.casefold() in names or not isinstance(body, str) or '\x00' in body):
            raise Invalid('agy 产物名或内容无效，只允许不带路径的文本源码和补丁。')
        names.add(name.casefold())
        size += len(name.encode('utf-8')) + len(body.encode('utf-8'))
        artifacts.append(dict(name=name, content=body))
    if size > 60000:
        raise Invalid('agy 交付超过 60 KB，请拆分成更小的工单。')
    return Delivery(answer.strip(), tuple(artifacts))
SLUG = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,140}\Z')
SETTINGS = {
    'agentMode': 'plan',
    'toolPermission': 'request-review',
    'allowNonWorkspaceAccess': False,
    'enableTerminalSandbox': True,
    'useG1Credits': False,
    'permissions': {'allow': [], 'deny': [
        f'{action}(*)' for action in ('read_file', 'write_file', 'read_url',
            'execute_url', 'download_url', 'command', 'unsandboxed', 'mcp')
    ]},
}


def executable():
    # Use the vendor install path, not a shell, project-local shim or PATH search.
    path = Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local')
    path = path / 'agy' / 'bin' / 'agy.exe'
    if not path.is_file():
        raise Invalid('未找到官方 agy CLI，请先安装 Google Antigravity CLI。')
    return str(path)


def _spawn(args, folder=None, stdin=None):
    try:
        return subprocess.Popen([executable(), *args], cwd=folder,
                                stdin=stdin or subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, encoding='utf-8', errors='replace',
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except OSError as exc:
        raise Invalid('无法启动官方 agy CLI。') from exc


def _stop(process):
    process.kill()
    try:
        process.communicate(timeout=3)
    except subprocess.TimeoutExpired:
        pass


def _collect(process, timeout, cancel=None, stop=None, payload=None):
    deadline = time.monotonic() + timeout
    if not cancel:
        try:
            out, err = process.communicate(timeout=timeout)
            return process.returncode, out, err
        except subprocess.TimeoutExpired as exc:
            _stop(process)
            raise Invalid('agy 模型目录查询超时。') from exc
    while not cancel.is_set() and not stop.is_set() and time.monotonic() < deadline:
        try:
            out, err = process.communicate(input=payload, timeout=0.5)
            return process.returncode, out, err
        except subprocess.TimeoutExpired:
            payload = None
    _stop(process)
    raise Invalid('agy 超时或已停止；不会自动重发工单。')


def _signed_out(text):
    text = text.casefold()
    return any(hint in text for hint in ('please sign in', 'not logged into', 'run agy login'))


def models():
    # Google documents a tab-separated slug/label catalogue on stdout.
    code, out, err = _collect(_spawn(['models']), 15)
    result = {}
    if code == 0:
        for line in out.splitlines():
            slug, tab, label = line.partition('\t')
            if tab and SLUG.fullmatch(slug) and label.strip() and 'orchestrator' not in slug:
                result[slug] = dict(model=PREFIX + slug, label='agy 备用 · ' + label.strip(),
                                    transport='agy')
    if result:
        return list(result.values())
    if _signed_out(out + err):
        raise Invalid('agy 尚未登录。请在本机执行 agy login 后刷新模型。')
    raise Invalid('没有从官方 agy 取得可派发的模型目录。')


def _response(code, out, err, structured=False):
    if _signed_out(err):
        raise Invalid('agy 登录已失效，请在本机执行 agy login。')
    # Tool output is never returned. Only known internal planning events may pass.
    terminal = []
    for line in out.splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except ValueError as exc:
            raise Invalid('agy 返回了无法校验的执行记录。') from exc
        if not isinstance(event, dict):
            raise Invalid('agy 返回了无法校验的执行记录。')
        if event.get('event') == 'step_update':
            step = event.get('step_update') or {}
            if step.get('step_type') in ('tool', 'tool_call') or step.get('tool_name') or step.get('tool_info'):
                info = step.get('tool_info')
                names = [step.get('tool_name'), info.get('name') if isinstance(info, dict) else None]
                used = {name for name in names if isinstance(name, str) and name}
                if len(used) != 1 or not used <= PLAN_TOOLS:
                    label = next(iter(used)) if len(used) == 1 else ''
                    detail = '（' + label + '）' if re.fullmatch(r'[a-zA-Z0-9_]{1,55}', label) else ''
                    raise Invalid('agy 报告了私密工单未授权的工具' + detail + '；未交付结果。')
        if event.get('event') == 'result':
            terminal.append(event.get('result') or {})
    if len(terminal) == 1 and _signed_out(terminal[0].get('error') or ''):
        raise Invalid('agy 登录已失效，请在本机执行 agy login。')
    if code != 0 or len(terminal) != 1 or terminal[0].get('status') != 'SUCCESS':
        raise Invalid('agy 未确认成功，本单不会自动重发。')
    if structured:
        return _delivery(terminal[0].get('structured_output'))
    answer = terminal[0].get('response')
    if not isinstance(answer, str) or not answer.strip():
        raise Invalid('agy 未返回文本交付。')
    return answer.strip()


def run(folder, prompt, selection, cancel, stop):
    slug = selection.removeprefix(PREFIX)
    if not selection.startswith(PREFIX) or not SLUG.fullmatch(slug) or 'orchestrator' in slug:
        raise Invalid('agy 模型标识无效。')
    if cancel.is_set() or stop.is_set():
        return
    # stdin is private to this process; text is never part of its command line.
    args = ['--model', slug, '--mode', 'plan', '--sandbox', '--disable-slash-commands',
            '--input-format', 'stream-json', '--output-format', 'stream-json',
            '--settings', json.dumps(SETTINGS, ensure_ascii=False),
            '--json-schema', json.dumps(SCHEMA)]
    prompt = ('交付协议：answer 写答复；artifacts 可提交最多八个文本源码、补丁或说明文件，'
              '每项填 name（仅文件名）和 content（完整内容）。无文件用空数组。'
              '只在结构化响应里交付，不调用文件、命令、联网、协作或转派工具。\n' + prompt)
    payload = json.dumps(dict(event='user', message=dict(content=prompt)), ensure_ascii=False) + '\n'
    return _response(*_collect(_spawn(args, folder, subprocess.PIPE), 900, cancel, stop, payload), structured=True)
