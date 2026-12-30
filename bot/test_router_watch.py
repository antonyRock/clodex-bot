#!/usr/bin/env python3
"""Сторож роутера не ходит через системный прокси VPN (С-309). Запуск: python3 bot/test_router_watch.py"""
import http.server, json, os, subprocess, sys, tempfile, threading, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
got = []


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(204)
        self.end_headers()

    def do_POST(self):
        got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *a):
        pass


srv = http.server.HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{srv.server_port}"
tmp = tempfile.mkdtemp()
open(tmp + "/key", "w").write("k")
for v in ("no_proxy", "NO_PROXY"):
    os.environ.pop(v, None)
for v in ("http_proxy", "https_proxy"):
    os.environ[v] = "http://127.0.0.1:9"      # прокси, которого уже нет
os.environ.update(MAC_RELAY=url, ROUTER_KEY_FILE=tmp + "/key", WATCH_STATE=tmp)
try:
    urllib.request.build_opener().open(url, timeout=5)
    sys.exit("проверка негодная: мёртвый прокси не мешает")
except OSError:
    pass
sys.path.insert(0, os.path.join(HERE, "..", "mac"))
import router_watch as rw  # noqa: E402

rw.notify("проверка")
assert len(got) == 1 and "проверка" in got[0]["text"], "сообщение не дошло"
assert urllib.request.build_opener().open(url, timeout=5).status == 204, "вход в роутер (свой opener)"
r = subprocess.run([sys.executable, "-c", f"import urllib.request; print(urllib.request.urlopen('{url}', timeout=5).status)"],
                   capture_output=True, text=True, env={**os.environ})
assert r.stdout.strip() == "204", "запасной агент: " + r.stderr[-200:]
print("ок: 4 проверки")
