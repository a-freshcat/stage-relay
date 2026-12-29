"""Read the signed-in Antigravity desktop catalog without using its UI or CLI."""

import ctypes
import http.client
import json
import os
import re
import socket
import struct
from ctypes import wintypes
from pathlib import Path

from .domain import Invalid

_ID = re.compile(r"[a-z0-9][a-z0-9.-]{0,110}", re.ASCII)
_TIER = re.compile(r"TEAMS_TIER_[A-Z_]{1,65}", re.ASCII)
_LIMIT = 2_000_000
_URL = "/exa.language_server_pb.LanguageServerService/GetUserStatus"
_KNOWN_TIERS = {
    "g1-pro-tier": {"TEAMS_TIER_PRO"},
    "g1-ultra-tier": {"TEAMS_TIER_PRO", "TEAMS_TIER_PRO_ULTIMATE"},
}
_WINDOW_NAMES = {"Low", "Medium", "High", "Extra High", "XHigh", "Minimal", "None"}


def _listening_ports():
    """Read IPv4 listener ownership from the OS, not from the discovery file."""
    if os.name != "nt":
        raise Invalid("原生 Antigravity 模型目录目前只支持 Windows 桌面。")
    iphlp = ctypes.WinDLL("iphlpapi", use_last_error=True)
    table = iphlp.GetExtendedTcpTable
    table.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), wintypes.BOOL,
        wintypes.ULONG, ctypes.c_int, wintypes.ULONG,
    ]
    table.restype = wintypes.DWORD
    size = wintypes.DWORD(0)
    if table(None, ctypes.byref(size), False, socket.AF_INET, 3, 0) != 122:
        return {}
    for _ in range(3):
        if not 4 <= size.value <= 8_000_000:
            return {}
        data = ctypes.create_string_buffer(size.value)
        code = table(data, ctypes.byref(size), False, socket.AF_INET, 3, 0)
        if code == 122:
            continue
        if code != 0:
            return {}
        listeners = {}
        count = struct.unpack_from("<I", data)[0]
        if 4 + 24 * count > len(data):
            return {}
        for i in range(count):
            _, addr, port, _, _, pid = struct.unpack_from("<6I", data, 4 + i * 24)
            if addr in (0, int.from_bytes(socket.inet_aton("127.0.0.1"), "little")):
                listeners.setdefault(socket.ntohs(port & 0xFFFF), set()).add(pid)
        return listeners
    return {}


def _image_path(pid):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
    ]
    kernel.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        s = ctypes.create_unicode_buffer(32768)
        n = wintypes.DWORD(len(s))
        return Path(s.value) if kernel.QueryFullProcessImageNameW(handle, 0, s, ctypes.byref(n)) else None
    finally:
        kernel.CloseHandle(handle)


def _discover():
    directory = Path.home() / ".gemini/antigravity/daemon"
    exe = Path(os.environ.get("LOCALAPPDATA", str(Path.home()/"AppData/Local"))) / (
        "Programs/antigravity/resources/bin/language_server.exe"
    )
    if not exe.is_file():
        raise Invalid("未找到已安装的 Antigravity 桌面服务。")
    ports = _listening_ports()
    results = {}
    for port, owners in ports.items():
        record = directory / f"hub_{port}.json"
        if not record.is_file() or record.is_symlink():
            continue
        try:
            with record.open("rb") as f:
                j = json.loads(f.read(4097))
            if not isinstance(j, dict):
                continue
            pid, token = j.get("pid"), j.get("csrfToken")
            if j.get("httpPort") != port or type(pid) is not int or owners != {pid}:
                continue
            actual = _image_path(pid)
            if actual is None or os.path.normcase(str(actual.resolve())) != os.path.normcase(str(exe.resolve())):
                continue
            if not isinstance(token, str) or not re.fullmatch("[a-zA-Z0-9-]{16,200}", token):
                continue
            results[(port, pid)] = token
        except (OSError, ValueError, TypeError):
            continue
    if len(results) != 1:
        raise Invalid("未找到唯一运行中的 Antigravity 桌面账号服务。刷新未改变现有设置。")
    ((port, pid), token), = results.items()
    return port, pid, token


def _tiers(u):
    plan = u.get("planStatus", {})
    info = plan.get("planInfo", {}) if isinstance(plan, dict) else {}
    tier = u.get("userTier", {})
    raw = info.get("teamsTier") if isinstance(info, dict) else None
    found = {raw} if isinstance(raw, str) and _TIER.fullmatch(raw) else set()
    if isinstance(tier, dict):
        found.update(_KNOWN_TIERS.get(tier.get("id"), ()))
    return found


def choices_from_status(data):
    """Intersect the account catalog with the desktop's real model/effort groups."""
    u = data.get("userStatus") if isinstance(data, dict) else None
    if not isinstance(u, dict) or not isinstance(u.get("userTier"), dict) or not u["userTier"].get("id"):
        raise Invalid("Antigravity 未返回已登录账号的模型权限。")
    v = u.get("cascadeModelConfigData", {})
    rows = v.get("clientModelConfigs")
    grouped = v.get("groupedModels")
    if not isinstance(rows, list) or not isinstance(grouped, dict):
        raise Invalid("Antigravity 没有返回可核对的模型和思考档位。")
    tiers = _tiers(u)
    allowed = {}
    duplicates = set()
    for r in rows:
        if not isinstance(r, dict):
            continue
        slug = r.get("modelId")
        if not isinstance(slug, str) or not _ID.fullmatch(slug) or "orchestrator" in slug:
            continue
        policy = r.get("allowedTiers")
        if r.get("enabled") is False or r.get("isSelectable") is False or r.get("disabled") is True:
            continue
        if policy and (not isinstance(policy, list) or not tiers.intersection(x for x in policy if isinstance(x, str))):
            continue
        if slug in allowed:
            duplicates.add(slug)
        allowed[slug] = r
    result = []
    for family, group in grouped.items():
        if not isinstance(family, str) or not _ID.fullmatch(family) or "orchestrator" in family or not isinstance(group, dict):
            continue
        label = group.get("displayName")
        levels = group.get("supportedThinkingLevels")
        if not isinstance(label, str) or not re.fullmatch(r"[a-zA-Z0-9 .+/-]{1,100}", label):
            continue
        if not isinstance(levels, list):
            continue
        for level in levels:
            if not isinstance(level, dict):
                continue
            effort, effort_label = level.get("thinkingSuffix"), level.get("thinkingDisplayName")
            if not isinstance(effort, str) or not _ID.fullmatch(effort) or effort_label not in _WINDOW_NAMES:
                continue
            slug = family + "-" + effort
            if slug not in allowed or slug in duplicates:
                continue
            result.append({
                "model": "desktop-model:" + slug, "label": label + " · " + effort_label,
                "family": family, "familyLabel": label, "effort": effort, "effortLabel": effort_label,
                "nativeLabel": label + " " + effort_label,
                "nativeEnum": (allowed[slug].get("modelOrAlias") or {}).get("model"),
            })
    if not result or len(result) > 140 or len({r["model"] for r in result}) != len(result):
        raise Invalid("当前 Antigravity 账号未返回可用的普通模型和档位。")
    return result


def read_catalog():
    port, pid, token = _discover()
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        # No redirects, no proxy, no network destination other than the verified loopback server.
        if _listening_ports().get(port) != {pid}:
            raise Invalid("Antigravity 连接已变化。请重新刷新。")
        conn.request("POST", _URL, body=b"{}", headers={
            "Content-Type": "application/json", "Connect-Protocol-Version": "1",
            "X-Codeium-Csrf-Token": token,
        })
        res = conn.getresponse()
        if res.status != 200:
            raise Invalid("Antigravity 拒绝了本机模型列表请求。")
        raw = res.read(_LIMIT + 1)
        if len(raw) > _LIMIT:
            raise Invalid("Antigravity 模型列表超出读取限制。")
        return choices_from_status(json.loads(raw))
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError) as exc:
        raise Invalid("读取 Antigravity 账号模型列表失败；未改用其他来源。") from exc
    finally:
        conn.close()
