#!/usr/bin/env python3
"""Mac-помощник не ходит через системный прокси VPN (С-308). Запуск: python3 bot/test_mac_agent.py"""
import http.server, os, sys, threading, urllib.request

for v in ("no_proxy", "NO_PROXY"):
    os.environ.pop(v, None)
for v in ("http_proxy", "https_proxy"):
    os.environ[v] = "http://127.0.0.1:9"      # прокси, которого уже нет


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(204)
        self.end_headers()

    def log_message(self, *a):
        pass


srv = http.server.HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{srv.server_port}/"
try:
    urllib.request.build_opener().open(url, timeout=5)
    sys.exit("проверка негодная: мёртвый прокси не мешает")
except OSError:
    pass
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "mac"))
import mac_agent  # noqa: E402,F401
assert urllib.request.urlopen(url, timeout=5).status == 204
print("ок: 2 проверки")
