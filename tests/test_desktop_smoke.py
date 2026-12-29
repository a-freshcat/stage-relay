import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from relay.desktop_smoke import arm, status


@unittest.skipUnless(shutil.which("node"), "Node is needed for the stdio probe")
class DesktopSmokeTest(unittest.TestCase):
    def test_real_node_mcp_server_roundtrip_and_no_duplicate(self):
        server = (Path(__file__).resolve().parents[1] / "integrations" /
                  "antigravity-desktop-probe" / "server.cjs")
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            token = arm(root)
            with self.assertRaises(FileExistsError):
                arm(root)
            with subprocess.Popen(["node", str(server)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True,
                                  env={**os.environ, "SR_DESKTOP_SMOKE_DIR": d}) as node:
                def tool(name, **args):
                    node.stdin.write(json.dumps({"id": 1, "jsonrpc": "2.0",
                        "method": "tools/call", "params": {
                        "name": name, "arguments": args}}) + "\n")
                    node.stdin.flush()
                    return json.loads(node.stdout.readline())["result"]

                try:
                    self.assertFalse(status(root, token))
                    self.assertEqual(tool("sr_probe_begin")["structuredContent"]["receipt"], token)
                    self.assertTrue(tool("sr_probe_begin")["isError"])
                    self.assertTrue(tool("sr_probe_return", receipt="0"*32, answer="OK")["isError"])
                    self.assertTrue(tool("sr_probe_return", receipt=token, answer="OTHER")["isError"])
                    self.assertFalse(status(root, token))
                    self.assertTrue(tool("sr_probe_return", receipt=token, answer="OK")["structuredContent"]["accepted"])
                    self.assertTrue(status(root, token))
                    self.assertTrue(tool("sr_probe_status", receipt=token)["structuredContent"]["done"])
                    self.assertTrue(tool("sr_probe_return", receipt=token, answer="OK")["isError"])
                finally:
                    node.stdin.close()
                    node.wait(timeout=5)
