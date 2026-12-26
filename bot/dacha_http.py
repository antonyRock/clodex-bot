#!/usr/bin/env python3
"""Кнопки отопления для iPhone («Команды» Apple): включить режим или прислать отчёт по своему дому.

Слушает 127.0.0.1:8102, снаружи — через nginx: POST https://<домен>/api/dacha/<report|winter|comfort|warm>
с заголовком «Authorization: Bearer <ключ>». Ключ — /root/.config/dacha.token (600), создаёт человек.
Умеет только эти четыре действия, только в своём доме (EWL_HOME): второй дом и другие устройства отсюда не меняются.
Ответ — готовый текст на экран телефона. Всю работу делает dacha.py, без ИИ."""
import hmac, os, subprocess, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN_FILE = os.environ.get("DACHA_TOKEN_FILE") or "/root/.config/dacha.token"
SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dacha.py")
PORT = 8102
ACTIONS = {"/report": ["report"], "/winter": ["mode", "зимний"], "/comfort": ["mode", "комфорт"], "/warm": ["mode", "прогрев"]}


def token():
    try:
        with open(TOKEN_FILE) as f:
            return f.read().strip()
    except OSError:
        return ""


def act(args):
    try:
        r = subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, timeout=100)
    except subprocess.TimeoutExpired:
        return "❌ eWeLink отвечает слишком долго. Нажми «Отчёт» и проверь, что включилось."
    if r.stderr.strip():
        print(r.stderr.strip()[-500:], flush=True)
    return r.stdout.strip().replace("**", "") or "❌ Не получилось. Подробности — в журнале сервера."


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, text):
        body = text.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        key, got = token(), self.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        if not key or not hmac.compare_digest(got.encode(), key.encode()):
            return self.reply(401, "❌ Ключ не подошёл.")
        if self.path not in ACTIONS:
            return self.reply(404, "❌ Такой кнопки нет.")
        text = act(ACTIONS[self.path])
        print(self.path, text.splitlines()[0], flush=True)
        self.reply(200, text)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
