"""Tests for POST /api/notify/sound and 3-tier Windows sound playback helper."""

import json
import sys
import threading
import types
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from relay.domain import Store
from relay.httpd import PanelServer, play_windows_sound


class NotifySoundApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        root = Path(self.tmp.name)
        self.store = Store(root / "workspace.sqlite3")
        self.server = PanelServer(("127.0.0.1", 0), self.store, connection_home=root / "home")
        self.played = []
        self.server.sound_player = lambda tone: (self.played.append(tone) or {
            "played": True, "engine": "mock", "tone": tone,
        })
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def _post(self, payload, auth=True):
        headers = {"Content-Type": "application/json", "X-Relay-Client": "panel"}
        if auth:
            headers["Cookie"] = f"relay_session={self.server.session_secret}"
        req = Request(
            f"{self.base}/api/notify/sound",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_valid_tones_invoke_sound_player(self):
        for tone in ("normal", "complete", "alert"):
            status, body = self._post({"tone": tone})
            self.assertEqual(status, 200)
            self.assertEqual(body, {"played": True, "engine": "mock", "tone": tone})
        self.assertEqual(self.played, ["normal", "complete", "alert"])

    def test_default_tone_when_omitted(self):
        status, body = self._post({})
        self.assertEqual(status, 200)
        self.assertEqual(body["tone"], "normal")
        self.assertEqual(self.played, ["normal"])

    def test_invalid_tone_rejected(self):
        with self.assertRaises(HTTPError) as ctx:
            self._post({"tone": "airhorn"})
        self.assertEqual(ctx.exception.code, 400)
        self.assertEqual(self.played, [])

    def test_requires_panel_auth(self):
        with self.assertRaises(HTTPError) as ctx:
            self._post({"tone": "normal"}, auth=False)
        self.assertEqual(ctx.exception.code, 403)


class PlayWindowsSoundUnitTest(unittest.TestCase):
    def test_maps_3_tiers_to_distinct_winsound_calls(self):
        calls = []
        fake_winsound = types.SimpleNamespace(
            MB_OK=0,
            MB_ICONHAND=16,
            MB_ICONASTERISK=64,
            SND_ALIAS=0x10000,
            SND_ASYNC=0x1,
            SND_NODEFAULT=0x2,
            MessageBeep=lambda code: calls.append(("beep", code)),
            PlaySound=lambda name, flags: calls.append(("play", name, flags)),
        )
        with mock.patch("relay.httpd.os.name", "nt"), mock.patch.dict(sys.modules, {"winsound": fake_winsound}):
            self.assertTrue(play_windows_sound("normal")["played"])
            self.assertTrue(play_windows_sound("complete")["played"])
            self.assertTrue(play_windows_sound("alert")["played"])
        self.assertEqual(calls[0], ("beep", 0))
        self.assertEqual(calls[1][0], "play")
        self.assertEqual(calls[1][1], "SystemAsterisk")
        self.assertEqual(calls[2], ("beep", 16))

    def test_complete_falls_back_to_asterisk_beep_when_alias_missing(self):
        calls = []
        def fail_play(*_a, **_kw):
            raise RuntimeError("alias missing")
        fake_winsound = types.SimpleNamespace(
            MB_OK=0,
            MB_ICONHAND=16,
            MB_ICONASTERISK=64,
            SND_ALIAS=0x10000,
            SND_ASYNC=0x1,
            SND_NODEFAULT=0x2,
            MessageBeep=lambda code: calls.append(("beep", code)),
            PlaySound=fail_play,
        )
        with mock.patch("relay.httpd.os.name", "nt"), mock.patch.dict(sys.modules, {"winsound": fake_winsound}):
            res = play_windows_sound("complete")
        self.assertTrue(res["played"])
        self.assertEqual(calls, [("beep", 64)])

    def test_non_windows_returns_unsupported(self):
        with mock.patch("relay.httpd.os.name", "posix"):
            res = play_windows_sound("normal")
        self.assertFalse(res["played"])
        self.assertEqual(res["engine"], "unsupported")


if __name__ == "__main__":
    unittest.main()
