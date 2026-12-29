"""A local, store-specific lease published only while the panel is serving."""

import json
import os
import secrets
import time
from pathlib import Path


def presence_path(data_dir, port):
    return Path(data_dir) / f".panel-{port}.active"


def active_instance(path):
    try:
        with path.open("rb") as stream:
            age = time.time() - os.fstat(stream.fileno()).st_mtime
            if not -2 <= age <= 10:
                return None
            value = json.loads(stream.read(512))
        pid, instance = value["pid"], value["instance"]
        if type(pid) is not int or pid <= 0 or not isinstance(instance, str) or not instance:
            return None
        if os.name == "nt":
            import _winapi

            handle = _winapi.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
            try:
                if _winapi.WaitForSingleObject(handle, 0) != _winapi.WAIT_TIMEOUT:
                    return None
            finally:
                _winapi.CloseHandle(handle)
        else:
            os.kill(pid, 0)
        return instance
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        return None


class PanelPresence:
    def __init__(self, data_dir, port):
        self.path = presence_path(data_dir, port)
        self.instance = secrets.token_hex(16)
        self.next_refresh = None

    def start(self):
        written = self.path.with_suffix(f".{self.instance}.tmp")
        try:
            written.write_text(json.dumps({"pid": os.getpid(), "instance": self.instance}), encoding="utf-8")
            os.replace(written, self.path)
        finally:
            written.unlink(missing_ok=True)
        self.next_refresh = time.monotonic() + 2

    def refresh(self):
        now = time.monotonic()
        if self.next_refresh is not None and now >= self.next_refresh:
            self.next_refresh = now + 2
            os.utime(self.path, None)

    def stop(self):
        if self.next_refresh is not None:
            self.next_refresh = None
            self.path.unlink(missing_ok=True)
