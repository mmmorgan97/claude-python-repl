"""End-to-end tests for the python-repl MCP server (stdlib only).

Run:  python tests/test_server.py
"""
import json
import os
import subprocess
import sys
import unittest

SERVER = os.path.join(os.path.dirname(__file__), "..", "plugins", "python-repl", "servers", "pyrepl_server.py")


class Client:
    def __init__(self):
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        self.p = subprocess.Popen([sys.executable, SERVER], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  text=True, encoding="utf-8", env=env)
        self.n = 0
        self.rpc("initialize", {"protocolVersion": "2025-06-18"})
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")

    def rpc(self, method, params=None):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}}) + "\n")
        self.p.stdin.flush()
        while True:
            msg = json.loads(self.p.stdout.readline())
            if msg.get("id") == self.n:
                return msg

    def call(self, name, **args):
        return self.rpc("tools/call", {"name": name, "arguments": args})["result"]

    def close(self):
        self.p.stdin.close()
        self.p.wait(10)


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = Client()

    @classmethod
    def tearDownClass(cls):
        cls.c.close()

    def text(self, res):
        return res["content"][0]["text"]

    def test_tools_listed(self):
        names = {t["name"] for t in self.c.rpc("tools/list")["result"]["tools"]}
        self.assertEqual(names, {"python_exec", "python_vars", "python_reset", "python_sessions"})

    def test_state_persists(self):
        self.c.call("python_exec", code="x = 21", session="persist")
        self.assertIn("=> 42", self.text(self.c.call("python_exec", code="x * 2", session="persist")))
        self.assertIn("x: int = 21", self.text(self.c.call("python_vars", session="persist")))

    def test_sessions_isolated(self):
        self.c.call("python_exec", code="secret = 1", session="a")
        res = self.c.call("python_exec", code="secret", session="b")
        self.assertTrue(res["isError"])
        self.assertIn("NameError", self.text(res))

    def test_stdout_unicode_and_errors(self):
        res = self.c.call("python_exec", code="print('مرحبا')\n1/0", session="u")
        self.assertIn("مرحبا", self.text(res))
        self.assertIn("ZeroDivisionError", self.text(res))
        self.assertTrue(res["isError"])

    def test_timeout_kills_only_that_session(self):
        self.c.call("python_exec", code="keep = 'ok'", session="survivor")
        res = self.c.call("python_exec", code="import time; time.sleep(30)", session="slow", timeout=1)
        self.assertIn("TIMEOUT", self.text(res))
        self.assertIn("'ok'", self.text(self.c.call("python_exec", code="keep", session="survivor")))

    def test_reset(self):
        self.c.call("python_exec", code="y = 1", session="r")
        self.assertIn("reset", self.text(self.c.call("python_reset", session="r")))
        self.assertTrue(self.c.call("python_exec", code="y", session="r")["isError"])

    def test_matplotlib_figure_returned(self):
        try:
            import matplotlib  # noqa: F401
        except ImportError:
            self.skipTest("matplotlib not installed")
        res = self.c.call("python_exec", code="import matplotlib.pyplot as plt\nplt.plot([1, 2, 3])", session="fig")
        self.assertTrue(any(part["type"] == "image" for part in res["content"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
