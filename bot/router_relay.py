#!/usr/bin/env python3
"""Посредник между ботом и домашним роутером (через Mac дома).

Сервер до роутера не достаёт: у дома нет своего внешнего адреса, а туннель (VPN) до сервера
рискует блокировкой адреса. Поэтому связь обратная: агент дома (mac/router_agent.py — на роутере или на Mac) сам
раз за разом спрашивает у сервера по HTTPS «есть ли команды» — для провайдера это обычный заход на сайт.

Слушает 127.0.0.1:8097. Снаружи через nginx доступны только два адреса (для Mac, по ключу в заголовке):
  GET  /api/router/poll    — Mac ждёт команду до 25 с; ответ 200 с командой или 204 «нет команд»
  POST /api/router/result  — Mac возвращает результат: {"id", "ok", "text"}
Только изнутри сервера (бот, router_cmd.py):
  POST /enqueue            — {"action", "args"}; ждёт ответа Mac до 45 с
  GET  /status             — когда Mac последний раз выходил на связь
Ключ — /root/.config/router-relay.token (тот же записан в Доступы.md и в настройках агента на Mac).
Очередь в памяти: при перезапуске службы неотправленные команды теряются — бот просто повторит.
"""
import hmac, itertools, json, os, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8097
TOKEN_FILE = os.environ.get("ROUTER_RELAY_TOKEN", "/root/.config/router-relay.token")
POLL_WAIT, RESULT_WAIT, MAX_BODY = 25, 60, 256 * 1024

cv = threading.Condition()
queue, results = [], {}
ids = itertools.count(1)
last_seen = 0.0


def token():
    try:
        return open(TOKEN_FILE).read().strip()
    except OSError:
        return ""


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, obj=None):
        body = b"" if obj is None else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def keyed(self):
        t = token()
        got = self.headers.get("X-Router-Key", "")
        return bool(t) and hmac.compare_digest(got.encode(), t.encode())

    def local(self):
        # снаружи сюда приходят только /poll и /result (так настроен nginx); прочее — только с самого сервера
        return self.client_address[0] == "127.0.0.1" and "X-Forwarded-For" not in self.headers

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise ValueError("too big")
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        global last_seen
        if self.path == "/poll":
            if not self.keyed():
                return self.send(403)
            deadline = time.time() + POLL_WAIT
            with cv:
                last_seen = time.time()
                while not queue and time.time() < deadline:
                    cv.wait(deadline - time.time())
                last_seen = time.time()
                if not queue:
                    return self.send(204)
                return self.send(200, queue.pop(0))
        if self.path == "/status" and self.local():
            return self.send(200, {"last_seen": last_seen, "ago": round(time.time() - last_seen) if last_seen else None})
        self.send(404)

    def do_POST(self):
        if self.path == "/result":
            if not self.keyed():
                return self.send(403)
            r = self.body()
            with cv:
                results[str(r.get("id"))] = {"ok": bool(r.get("ok")), "text": str(r.get("text", ""))[:20000]}
                cv.notify_all()
            return self.send(200, {"ok": True})
        if self.path == "/enqueue" and self.local():
            r = self.body()
            cid = str(next(ids))
            with cv:
                if not last_seen or time.time() - last_seen > POLL_WAIT + 35:
                    ago = "ни разу с запуска службы" if not last_seen else time.strftime("в %H:%M %d.%m", time.localtime(last_seen))
                    return self.send(503, {"ok": False, "text": f"Агент дома не на связи (последний раз {ago}). "
                                           "Он работает на роутере: проверьте, что дома есть интернет и флешка в роутере на месте."})
                queue.append({"id": cid, "action": r.get("action"), "args": r.get("args") or [], "devices": r.get("devices") or {}, "ts": time.time()})
                cv.notify_all()
                deadline = time.time() + RESULT_WAIT
                while cid not in results and time.time() < deadline:
                    cv.wait(deadline - time.time())
                res = results.pop(cid, None)
                if res is None:
                    queue[:] = [q for q in queue if q["id"] != cid]   # не выполнять с опозданием
                    return self.send(504, {"ok": False, "text": "Агент дома не ответил за 60 секунд — команда отменена. Попробуйте ещё раз."})
                return self.send(200, res)
        self.send(404)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
