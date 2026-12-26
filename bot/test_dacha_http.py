"""Кнопки дачи для iPhone: ключ, список действий, текст. python3 bot/test_dacha_http.py"""
import os, sys, tempfile, threading, unittest, urllib.error, urllib.request
from http.server import ThreadingHTTPServer
from types import SimpleNamespace
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dacha, dacha_http as W


class T(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.key = os.path.join(d.name, "k")
        with open(self.key, "w") as f:
            f.write("secret\n")
        self.calls = []
        def run(cmd, **kw):
            self.calls.append(cmd[2:])
            return SimpleNamespace(stdout="🏠 **Дом**\nвсё ок\n", stderr="", returncode=0)
        self.run = run
        for p in (mock.patch.object(W, "TOKEN_FILE", self.key), mock.patch.object(W.subprocess, "run", lambda *a, **k: self.run(*a, **k)),
                  mock.patch("builtins.print")):
            p.start()
            self.addCleanup(p.stop)
        s = ThreadingHTTPServer(("127.0.0.1", 0), W.H)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        self.url = f"http://127.0.0.1:{s.server_port}"

    def ask(self, path, key="secret", method="POST"):
        req = urllib.request.Request(self.url + path, method=method, headers={"Authorization": "Bearer " + key} if key else {})
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=5) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read().decode()

    def test_actions(self):
        for path, args in W.ACTIONS.items():
            self.assertEqual(self.ask(path), (200, "🏠 Дом\nвсё ок"))
            self.assertEqual(self.calls[-1], args)
            self.assertTrue(args == ["report"] or args[1] in dacha.MODES)
            self.assertNotIn("мама", args)

    def test_key(self):
        for key in ("", "wrong", "ключ".encode().decode("latin-1")):
            self.assertEqual(self.ask("/winter", key)[0], 401)
        with open(self.key, "w"):
            pass
        self.assertEqual(self.ask("/winter", "")[0], 401)   # пустой файл ключа не открывает вход
        self.assertEqual(self.calls, [])

    def test_unknown(self):
        self.assertEqual(self.ask("/mama")[0], 404)
        self.assertEqual(self.ask("/winter", method="GET")[0], 501)
        self.assertEqual(self.calls, [])

    def test_failures(self):
        self.run = lambda *a, **k: SimpleNamespace(stdout="", stderr="Traceback", returncode=1)
        self.assertIn("Не получилось", self.ask("/report")[1])
        def slow(*a, **k):
            raise W.subprocess.TimeoutExpired("x", 1)
        self.run = slow
        self.assertIn("слишком долго", self.ask("/warm")[1])


if __name__ == "__main__":
    unittest.main()
