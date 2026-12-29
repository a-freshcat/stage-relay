"""Validate a single input selected in the panel before copying it."""
import os
import re
import stat
from pathlib import Path

from .domain import Invalid

EXTENSIONS = {'.txt','.md','.py','.js','.jsx','.ts','.tsx','.css','.html','.vue','.rs',
              '.go','.java','.c','.h','.cpp','.hpp','.cs','.kt','.swift','.rb','.sql'}
LIMIT = 32000
MEDIA = {'.jpg','.jpeg','.png','.webp','.mp4','.mov','.webm'}
MEDIA_LIMIT = 128 * 1024 * 1024


# Suggestions only. Never probe a path or open a file while rendering drafts.
_PATH = re.compile(
    r"""(?P<quote>["'\x60“])(?P<quoted>[^"'\x60“”\r\n]{1,512}\.[a-zA-Z0-9]{1,10})["'\x60”]"""
    r"""|(?:^|[\s，。；：（(【])(?P<plain>[\w./\\-]{1,512}\.[a-zA-Z0-9]{1,10})(?=$|[\s,;:，。；：、）)】])"""
)


def redact_workspace(task, cwd):
    # Keep a file reference but do not forward the supervisor's local root.
    root = r'[\\/]'.join(re.escape(p) for p in cwd.replace('\\','/').rstrip('/').split('/'))
    if not root:
        return task
    return re.sub(root + r'[\\/](?=[^\\/:*?"<>|\r\n]{1,512}(?:[\\/][^\\/:*?"<>|\r\n]{1,512})*\.[a-zA-Z0-9]{1,10}\b)',
                  '', task, flags=re.I if os.name == 'nt' else 0)


def relative_name(workspace, name):
    if not isinstance(name,str):
        raise Invalid('请指定工作区内的文件。')
    name = name.strip()
    if len(name)>1 and name[0] in '"\x60' and name[-1]==name[0]:
        name = name[1:-1]
    if Path(name).is_absolute():
        try:
            name = str(Path(name).relative_to(Path(workspace)))
        except ValueError:
            raise Invalid('文件不在主管工作区内，不能授权。') from None
    return name.replace('\\','/').removeprefix('./')


def file_suggestions(task, cwd):
    choices, unsupported = {}, False
    for match in _PATH.finditer(redact_workspace(task,cwd)):
        try:
            name = relative_name(cwd, match['quoted'] or match['plain'])
        except Invalid:
            continue
        if ':' in name or any(not p or p.startswith('.') for p in name.split('/')):
            continue
        if Path(name).suffix.lower() in EXTENSIONS:
            choices.setdefault(os.path.normcase(name),name)
        elif Path(name).suffix.lower() in MEDIA:
            choices.setdefault(os.path.normcase(name),name)
            unsupported = True
    return dict(files=list(choices.values()),hasImages=unsupported)


def checked_file(workspace, name, *, media=False):
    root = Path(workspace)
    if not isinstance(name, str) or not root.is_absolute() or str(root).startswith('\\\\'):
        raise Invalid('只支持本机工作区内的相对文件名。')
    name = relative_name(workspace,name)
    parts = name.replace('\\','/').split('/')
    if any(not p or p.startswith('.') or p.endswith((' ','.')) or ':' in p or
           any(ord(c)<32 for c in p) or Path(p).is_absolute() or getattr(os.path, 'isreserved', lambda value: False)(p)
           or p.casefold() in {'data-live','node_modules','agents.md','claude.md','gemini.md'}
           for p in parts) or Path(parts[-1]).suffix.lower() not in (MEDIA if media else EXTENSIONS):
        raise Invalid('请指定工作区内已有的单个源码或文本文件，不能使用隐藏目录或跳转路径。')
    path = root.joinpath(*parts)
    try:
        for entry in (path, *path.parents):
            info = entry.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info,'st_file_attributes',0) & 1024:
                raise Invalid('不能授权链接或重定向目录。')
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or path.resolve(strict=True) != root.resolve(strict=True).joinpath(*parts):
            raise Invalid('只允许普通独立文件。')
        with path.open('rb') as stream:
            if not os.path.samestat(info, os.fstat(stream.fileno())):
                raise Invalid('文件已被替换。')
            if media:
                if not 0 < info.st_size <= MEDIA_LIMIT:
                    raise Invalid('媒体为空或超过 128 MiB。')
                raw = stream.read(info.st_size+1)
                if len(raw)!=info.st_size:
                    raise Invalid('媒体读取时已变化。')
                return path,info,raw
            raw = stream.read(LIMIT+1)
        if len(raw)>LIMIT or b'\0' in raw:
            raise Invalid('只支持不超过 32000 字节的 UTF-8 文本。')
        raw.decode('utf-8')
        return path, info, raw
    except Invalid:
        raise
    except (OSError, ValueError, RuntimeError) as exc:
        raise Invalid('无法核对工作区文件，请检查路径和 UTF-8 编码。') from exc
