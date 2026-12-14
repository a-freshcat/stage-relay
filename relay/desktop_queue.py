"""Opt-in spool for a dedicated Antigravity private-order workspace.

No order is released here until PrivateDesk has recorded its approved version.
The installed project-local plugin and SR share a local private queue. A lost
claim never causes retry or transport fallback.
"""
import http.client
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import tempfile
import time
from pathlib import Path

from .domain import Invalid
from . import antigravity_catalog

MODEL = "desktop:project-selected"
EXACT_PREFIX = "desktop-model:"
NATIVE_RECEIPT_TTL = 15 * 60
LEGACY_RECEIPT_TTL = 3 * 60
SLUG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,140}", re.ASCII)
LABEL = "Antigravity 桌面 · 使用专用项目的模型"
KEY = re.compile(r"[0-9a-f]{64}", re.ASCII)
FOREGROUND_MODELS = {
    "gemini-4-hydrogen-medium": "Gemini 4 Hydrogen Medium",
    "gemini-4-neon-medium": "Gemini 4 Neon Medium",
}


def foreground_enabled():
    return sys.platform == "win32" and os.environ.get("STAGE_RELAY_DESKTOP_NATIVE_UI") == "1"



def enabled():
    root = os.environ.get("STAGE_RELAY_DESKTOP_SPOOL", "")
    key = os.environ.get("STAGE_RELAY_DESKTOP_KEY", "")
    project = os.environ.get("STAGE_RELAY_DESKTOP_PROJECT_ROOT", "")
    return bool(root and Path(root).is_absolute() and project and Path(project).is_absolute()
                and KEY.fullmatch(key))


def configure(data_dir):
    """Desktop launcher loads this per-store; commands/CI remain opt-in."""
    path = Path(data_dir) / "desktop-pairing.json"
    if not path.is_file():
        return
    try:
        with path.open(encoding="utf-8") as f:
            cfg = json.loads(f.read(8193))
        mapping = {"STAGE_RELAY_DESKTOP_SPOOL": "spool",
                   "STAGE_RELAY_DESKTOP_KEY": "key",
                   "STAGE_RELAY_DESKTOP_PROJECT_ROOT": "project_root"}
        if isinstance(cfg, dict) and set(cfg) in (set(mapping.values()), set(mapping.values()) | {"foreground"}):
            root, spool = Path(cfg["project_root"]), Path(cfg["spool"])
            if (root.is_absolute() and spool.is_absolute() and root.is_dir()
                    and spool.is_dir() and KEY.fullmatch(cfg["key"])):
                for k, field in mapping.items():
                    os.environ[k] = cfg[field]
                os.environ["STAGE_RELAY_DESKTOP_NATIVE_UI"] = "1" if cfg.get("foreground") is True else "0"
                os.environ["STAGE_RELAY_DESKTOP_USE_APP_CATALOG"] = "1" if cfg.get("foreground") is True else "0"
    except (OSError, TypeError, ValueError, AttributeError):
        pass


def connected():
    if not enabled():
        return False
    try:
        path = Path(os.environ["STAGE_RELAY_DESKTOP_SPOOL"]) / "presence.json"
        with path.open("rb") as f:
            row = decode(bytes.fromhex(os.environ["STAGE_RELAY_DESKTOP_KEY"]), f.read(8193))
        return (Path(row["root"]).resolve(strict=True) ==
                Path(os.environ["STAGE_RELAY_DESKTOP_PROJECT_ROOT"]).resolve(strict=True)
                and 0 <= time.time()*1000 - row["at"] <= 20_000)
    except (OSError, RuntimeError, KeyError, ValueError, TypeError, AttributeError):
        return False


def digest(key, data):
    return hmac.new(key, data, hashlib.sha256).hexdigest()


def encode(key, row):
    raw = json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return json.dumps({"data": raw.decode("utf-8"), "mac": digest(key, raw)},
                      ensure_ascii=False).encode("utf-8")


def decode(key, raw):
    envelope = json.loads(raw)
    data = envelope["data"].encode("utf-8")
    if not hmac.compare_digest(envelope["mac"], digest(key, data)):
        raise ValueError("Invalid desktop message signature")
    return json.loads(data)


def publish(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        tmp = Path(temp.name)
        temp.write(content)
    try:
        # Atomic, exclusive publication: if an entry exists, never replace it.
        os.link(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def exact_choices():
    if not enabled():
        return []
    if foreground_enabled() and os.environ.get("STAGE_RELAY_DESKTOP_USE_APP_CATALOG") == "1":
        return antigravity_catalog.read_catalog()
    try:
        with (Path(os.environ["STAGE_RELAY_DESKTOP_SPOOL"]) / "model-catalog.json").open("rb") as f:
            rows = decode(bytes.fromhex(os.environ["STAGE_RELAY_DESKTOP_KEY"]), f.read(65536))["models"]
        if not isinstance(rows,list) or len(rows)>100:
            return []
        return [{"model": EXACT_PREFIX + row["slug"], "label": FOREGROUND_MODELS.get(row["slug"], row["label"])}
                for row in rows if SLUG.fullmatch(row["slug"]) and
                (not foreground_enabled() or row["slug"] in FOREGROUND_MODELS) and
                isinstance(row["label"],str) and 0<len(row["label"])<=160]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


class _DesktopBackground:
    """Use only the proved, authenticated native desktop service on loopback."""
    _METHODS = {"GetUserStatus", "GetAllCascadeTrajectories", "SendUserCascadeMessage"}

    def __init__(self):
        self.port, self.pid, self._key = antigravity_catalog._discover()

    def call(self, method, payload):
        if method not in self._METHODS or antigravity_catalog._listening_ports().get(self.port) != {self.pid}:
            raise Invalid("Antigravity 后台连接已变化，未自动重发。")
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=12)
        try:
            conn.request("POST", "/exa.language_server_pb.LanguageServerService/" + method,
                         json.dumps(payload, ensure_ascii=False).encode("utf-8"), {
                "Content-Type": "application/json", "Connect-Protocol-Version": "1",
                "X-Codeium-Csrf-Token": self._key,
            })
            res = conn.getresponse()
            if res.status != 200:
                raise Invalid(f"Antigravity 后台拒绝 {method}（HTTP {res.status}），未自动重发。")
            raw = res.read(2_000_001)
            if len(raw) > 2_000_000:
                raise Invalid("Antigravity 的后台返回过大，未自动重发。")
            value = json.loads(raw or b"{}")
            if not isinstance(value, dict):
                raise Invalid("Antigravity 的后台返回格式无效。")
            return value
        except (OSError, ValueError, http.client.HTTPException) as exc:
            raise Invalid(f"Antigravity 后台 {method} 回执未确认，未自动重发。") from exc
        finally:
            conn.close()

    def conversations(self, project):
        from urllib.parse import unquote
        raw = self.call("GetAllCascadeTrajectories", {}).get("trajectorySummaries")
        if not isinstance(raw, dict):
            raise Invalid("Antigravity 未返回会话列表。")
        workspace = unquote(project.as_uri()).casefold()
        choices = {}
        for cid, info in raw.items():
            if not isinstance(cid, str) or not isinstance(info, dict) or not re.fullmatch(
                    r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", cid):
                continue
            roots = info.get("workspaces")
            # The map key is cascadeId; trajectoryId identifies a different object.
            if (info.get("trajectoryType") != "CORTEX_TRAJECTORY_TYPE_CASCADE" or
                not isinstance(roots, list) or len(roots) != 1 or not isinstance(roots[0], dict)):
                continue
            uri = roots[0].get("workspaceFolderAbsoluteUri")
            if not isinstance(uri, str) or unquote(uri).casefold() != workspace:
                continue
            title = info.get("summary")
            stamp = info.get("lastModifiedTime")
            choices[cid] = dict(id=cid, title=title[:120] if isinstance(title,str) and title.strip() else "会话 "+cid[-8:],
                                updated=stamp[:40] if isinstance(stamp,str) else "",
                                idle=info.get("status")=="CASCADE_RUN_STATUS_IDLE")
        return choices

    def require_idle(self, project, cid):
        row = self.conversations(project).get(cid)
        if not row or not row["idle"]:
            raise Invalid("原会话不存在、工作区不符或正在忙；没有派发，也没有新建。")
        return row

    def model_enum(self, model):
        rows = antigravity_catalog.choices_from_status(self.call("GetUserStatus", {}))
        native_enum = next((r.get("nativeEnum") for r in rows if r["model"]==EXACT_PREFIX+model), None)
        if not isinstance(native_enum, str) or not re.fullmatch(r"MODEL_[A-Z0-9_]{1,80}", native_enum):
            raise Invalid("账号或接口未验证到所选模型档位；未派发。")
        return native_enum

    def send(self, cid, native_enum, ticket, cap):
        self.call("SendUserCascadeMessage", {
            "cascadeId":cid, "cascadeConfig":{"plannerConfig":{"planModel":native_enum}},
            "items":[{"text":f"SR-DESKTOP-ORDER-V2 {ticket} {cap}"}],
        })

def existing_conversations():
    if not enabled() or not foreground_enabled():
        raise Invalid("请先连接已配对的 Antigravity 桌面服务。")
    project = Path(os.environ["STAGE_RELAY_DESKTOP_PROJECT_ROOT"]).resolve(strict=True)
    return sorted(_DesktopBackground().conversations(project).values(),
                  key=lambda x:x["updated"], reverse=True)


def _dispatch_background(project, model, ticket, cap, lease, cancel, stop, cid):
    if not model or not cid or cancel.is_set() or stop.is_set():
        return None
    client = _DesktopBackground()
    native_enum = client.model_enum(model)
    client.require_idle(project, cid)
    if cancel.is_set() or stop.is_set():
        return None
    with lease.open("xb"):
        pass
    client.send(cid, native_enum, ticket, cap)
    return cid


def _approved_transcript_tools(rows, files):
    calls = [t for row in rows for t in (row.get("tool_calls") or ())]
    if not files:
        return not calls
    seen = set()
    for tool in calls:
        if not isinstance(tool, dict):
            return False
        name = tool.get("name")
        kind = {"read_file":"input", "view_file":"input", "write_file":"output", "write_to_file":"output"}.get(name)
        args = tool.get("args")
        if isinstance(args, str):
            args = json.loads(args)
        if not kind or not isinstance(args, dict) or not files.get(kind):
            return False
        keys = ("Path", "AbsolutePath", "TargetFile", "path", "file_path")
        values = [args[k] for k in keys if k in args]
        # Native trace values may be JSON strings nested within the args object.
        values = [json.loads(v) if isinstance(v, str) and v.startswith('"') else v for v in values]
        expected = Path(files[kind])
        if not values or any(not isinstance(v, str) or not Path(v).is_absolute() or
                             Path(v).resolve() != expected.resolve() for v in values):
            return False
        seen.add(kind)
    return "input" in seen and (not files.get("output") or "output" in seen)


def _native_text(home, key, ticket, cap, model, *, expected_cid=None, files=None):
    """Read only the settled answer to the unique signed desktop turn."""
    try:
        with (home / f"{ticket}.model-ok.json").open("rb") as f:
            proof = decode(key, f.read(4097))
        cid = proof.get("conversationId", "")
        if expected_cid is not None and cid != expected_cid:
            return None
        if proof.get("ticket") != ticket or proof.get("model") != model or not re.fullmatch(
            r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", cid
        ):
            return None
        root = (Path.home()/".gemini/antigravity/brain").resolve(strict=True)
        implied = root / cid / ".system_generated/logs/transcript.jsonl"
        if implied.resolve(strict=True) != implied:
            return None
        with implied.open("rb") as f:
            before = os.fstat(f.fileno())
            if before.st_size > 4_000_000 or time.time() - before.st_mtime < 1.5:
                return None
            raw = f.read(4_000_001)
            after = os.fstat(f.fileno())
        if not raw.endswith(b"\n") or len(raw) > 4_000_000 or (
            before.st_mtime_ns, before.st_size
        ) != (after.st_mtime_ns, after.st_size):
            return None
        rows = [json.loads(line) for line in raw.splitlines()]
        marker = f"<USER_REQUEST>\nSR-DESKTOP-ORDER-V2 {ticket} {cap}\n</USER_REQUEST>"
        explicit = [i for i,r in enumerate(rows) if r.get("type")=="USER_INPUT" and r.get("source")=="USER_EXPLICIT"]
        marked = [i for i in explicit if rows[i].get("content","").replace("\r\n","\n").startswith(marker+"\n")]
        if len(marked)!=1 or marked[0]!=explicit[-1]:
            return None
        rows = rows[marked[0]+1:]
        head = rows[-1]
        if (head.get("type"), head.get("source"), head.get("status"), head.get("model")) != (
            "PLANNER_RESPONSE", "MODEL", "DONE", model
        ) or not _approved_transcript_tools(rows, files):
            return None
        answer = head.get("content")
        if isinstance(answer,str) and 0<len(answer.strip())<=64000:
            return answer.strip()
    except (OSError, ValueError, TypeError, AttributeError, KeyError, IndexError, RuntimeError):
        return None
    return None


def run(prompt, cancel, stop, *, ttl=None, model=None, files=None, conversation=None):
    background = foreground_enabled()
    if ttl is None:
        ttl = NATIVE_RECEIPT_TTL if background else LEGACY_RECEIPT_TTL
    if not enabled():
        raise Invalid("桌面派单未配置，请勿自动改用其他入口。")
    if not isinstance(prompt, str) or not 0 < len(prompt.encode("utf-8")) <= 256_000:
        raise Invalid("桌面工单文本为空或过长。")
    if model is not None:
        if not isinstance(model, str) or not SLUG.fullmatch(model):
            raise Invalid("所选桌面模型标识无效；未派发。")
        selected = next((row for row in exact_choices() if row["model"] == EXACT_PREFIX + model), None)
        if selected is None:
            raise Invalid("所选桌面模型或档位已不可用；未派发。")
    if cancel.is_set() or stop.is_set():
        return None
    home = Path(os.environ["STAGE_RELAY_DESKTOP_SPOOL"]).resolve(strict=True)
    key = bytes.fromhex(os.environ["STAGE_RELAY_DESKTOP_KEY"])
    ticket = secrets.token_hex(16)
    cap = secrets.token_hex(24)
    request = home / f"{ticket}.request.json"
    receipt = home / f"{ticket}.result.json"
    lease = home / f"{ticket}.claim"
    expires = int(time.time() * 1000) + ttl * 1000
    project = Path(os.environ["STAGE_RELAY_DESKTOP_PROJECT_ROOT"]).resolve(strict=True)
    end = time.monotonic() + ttl
    cid = None
    try:
        if files and (not background or not model):
            raise Invalid('文件仅支持已验证的桌面工单。')
        if background and not conversation:
            raise Invalid("请先选择已有 Antigravity 会话；没有新建。")
        publish(request, encode(key, dict(ticket=ticket, cap=cap, prompt=prompt, expires=expires, model=model,
                                      files=files, root=str(project), conversation=conversation, result_mode='transcript' if background else 'tool')))
        if background:
            cid = _dispatch_background(project, model, ticket, cap, lease, cancel, stop, conversation)
        while time.monotonic() < end and not cancel.is_set() and not stop.is_set():
            if receipt.is_file():
                with receipt.open("rb") as f:
                    raw = f.read(280_001)
                try:
                    if len(raw) > 280_000:
                        raise ValueError("desktop result too large")
                    result = decode(key, raw)
                    if result.get("ticket") != ticket or result.get("cap") != cap or not lease.is_file():
                        raise ValueError("desktop result not tied to this order")
                    if model is not None:
                        approval_path = home / f"{ticket}.model-ok.json"
                        with approval_path.open("rb") as f:
                            approval = decode(key, f.read(4097))
                        if approval.get("ticket") != ticket or approval.get("model") != model or (cid and approval.get("conversationId") != cid):
                            raise ValueError("desktop model was not verified")
                    answer = result["answer"]
                    if not isinstance(answer, str) or not 0 < len(answer) <= 64_000:
                        raise ValueError("bad answer")
                    return answer
                except Invalid:
                    raise
                except (ValueError, TypeError, KeyError, AttributeError) as exc:
                    raise Invalid("桌面回执验证失败；未自动重发。") from exc
            if background and lease.is_file():
                answer = _native_text(home, key, ticket, cap, model, expected_cid=cid, files=files)
                if answer is not None:
                    return answer
            cancel.wait(0.20)
        if cancel.is_set() or stop.is_set():
            return None
        if lease.exists():
            if background:
                raise Invalid("已达到 Antigravity 回执等待上限。原会话可能仍在运行或已完成；请先查看原会话，不会自动重发。")
            raise Invalid("桌面领取后未收到有效回执；不会自动重发。")
        raise Invalid("专用桌面项目未领取工单；未改用其他入口。")
    finally:
        request.unlink(missing_ok=True)
        receipt.unlink(missing_ok=True)
        lease.unlink(missing_ok=True)
        (home / f"{ticket}.model-ok.json").unlink(missing_ok=True)
