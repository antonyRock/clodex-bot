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

Mac-помощник (2026-12-05, mac/mac_agent.py): задачи, которые бот не может сделать с сервера (барбершоп, Авито…).
Отдельная очередь, тот же ключ. Задача идёт минуты, поэтому бот не ждёт: ответ забирает позже.
  GET  /api/mac/poll   — Mac ждёт задачу до 25 с (снаружи, по ключу)
  POST /api/mac/result — Mac возвращает {"id", "ok", "text"} (снаружи, по ключу)
  POST /api/mac/file   — файл к идущей задаче (С-312, 2026-12-26; снаружи, по ключу): сырые байты, заголовки X-Task-Id
                         и X-File-Name; только для задачи, которую Mac выполняет сейчас, до MAC_FILE_MAX файлов по
                         MAC_FILE_SIZE. Кладётся в MAC_FILES/<id>/, путь уходит боту вместе с ответом (/mac/done, "files").
  POST /mac/enqueue    — {"text", "chat", "src", "confirm"} → сразу {"ok", "id"} или 503, если Mac не на связи
                         (изнутри: mac_cmd.py бота и MCP Clodex). confirm=true — обязательство (записать, купить):
                         задача ждёт кнопку «✅ Выполнять» в Telegram и только потом уходит на Mac
  POST /api/mac/ask    — просьба «Рук mini» о кнопке (С-313, 2026-12-26; снаружи, по ключу): {"text", "src", "ruki"}.
                         Сама ничего не запускает: задача уходит на Mac только после кнопки владельца.
  POST /api/mac/notify — «Руки mini» закончили долгую задачу: {"text", "ok"} → сообщение владельцу (снаружи, по ключу)
  «ruki» в /mac/enqueue и /api/mac/ask — {"tool", "args"}: готовое действие «Рук mini» (mac/ruki_mini.py), без Claude на Mac.
  quiet=true в /mac/enqueue — ответ заберёт mac_cmd.py через /mac/wait, отдельным сообщением он не придёт.
  GET  /mac/wait?id=&sec= — дождаться ответа тихой задачи; не успела — ответ придёт сообщением (изнутри)
  POST /mac/confirm    — {"id", "token", "ok"} — нажата кнопка (изнутри, только бот: одноразовый токен есть лишь в кнопке)
  GET  /mac/done       — готовые ответы и запросы подтверждения, забираются один раз (изнутри, бот)
  GET  /mac/task?id=   — состояние и ответ задачи; без id — последние (изнутри, MCP Clodex)
  GET  /mac/status     — на связи ли Mac, что выполняет, сколько в очереди (изнутри)
  GET  /api/mac/code   — текущий mac_agent.py из репозитория на сервере и его sha256 (снаружи, по ключу): Mac-помощник
                         сам обновляется после выкладки (С-306, 2026-12-22). Код в репозиторий попадает только через
                         GitHub main — деплоем владельца или его кнопкой «✅ Применить».
  GET  /api/mac/tunnel — Claude на Mac-помощнике ходит к Anthropic через сервер (С-308, 2026-12-24; снаружи, по ключу):
                         Anthropic не пускает российский адрес (403 region not allowed), а VPN на Mac mini после
                         перезагрузки сам не включается. Заголовки X-Tunnel-Host и X-Tunnel-Port, ответ 101 — дальше
                         сырой поток TLS между Claude на Mac и Anthropic (сервер шифрованное не читает).
                         Пускает только к адресам Anthropic (TUNNEL_HOSTS) и только на порт 443: это не открытый прокси.
Подтверждение кнопкой, а не словами в тексте (решение владельца 2026-12-05): слова «владелец подтвердил» может
подделать вредное письмо, которое прочитала модель; кнопку в Telegram нажимает только человек.
"""
import hashlib, hmac, ipaddress, itertools, json, os, re, secrets, select, shutil, socket, threading, time, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8097
TOKEN_FILE = os.environ.get("ROUTER_RELAY_TOKEN", "/root/.config/router-relay.token")
POLL_WAIT, RESULT_WAIT, MAX_BODY = 25, 60, 256 * 1024

cv = threading.Condition()
queue, results = [], {}
ids = itertools.count(1)
last_seen = 0.0
MAC_BUSY_MAX = 20 * 60                       # задача на Mac дольше 20 мин — считаем, что он пропал
PENDING_MAX = 10                              # кнопок, ждущих владельца, одновременно (просьбы «Рук mini»)
CONFIRM_TTL = 30 * 60                         # кнопка «Выполнять» действует 30 мин
MAC_CODE = os.environ.get("MAC_CODE", "/root/clodex-bot/mac/mac_agent.py")   # выложенная версия Mac-помощника
mac = {"queue": [], "done": [], "running": None, "seen": 0.0,   # running: {"id", "text", "chat", "since"}
       "pending": {},                        # id → задача, ждущая кнопки (с одноразовым токеном)
       "tasks": {},                          # id → {"state", "text", "src", "confirm", "answer", "ok", "t"} — последние 30
       "files": {}}                          # id → пути файлов, пришедших к идущей задаче (уйдут боту с ответом)
MAC_FILES = os.environ.get("MAC_FILES", "/root/Claude_кэш/mac-files")   # фото и листы-превью от Mac для Telegram
MAC_FILE_SIZE, MAC_FILE_MAX, MAC_FILE_DAYS = 25 * 1024 * 1024, 10, 3   # МБ на файл, файлов на задачу, сколько хранить
MAC_FILE_EXT = (".jpg", ".jpeg", ".png", ".heic", ".gif", ".mov", ".mp4", ".pdf")


TUNNEL_HOSTS = ("anthropic.com", "claude.ai", "claude.com")   # и их поддомены: API, вход и обновление входа Claude Code
TUNNEL_MAX, TUNNEL_IDLE = 32, 10 * 60          # одновременных туннелей; тишина дольше 10 мин — закрыть
tunnels = threading.BoundedSemaphore(TUNNEL_MAX)


def tunnel_allowed(host, port):
    host = (host or "").lower().rstrip(".")
    return port == 443 and any(host == d or host.endswith("." + d) for d in TUNNEL_HOSTS)


def tunnel_connect(host, port):
    """Соединение с адресом Anthropic; только публичные IP (не внутренние адреса сервера)."""
    err = None
    for fam, typ, proto, _, addr in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        if not ipaddress.ip_address(addr[0]).is_global:
            continue
        try:
            s = socket.socket(fam, typ, proto)
            s.settimeout(15)
            s.connect(addr)
            return s
        except OSError as e:
            err = e
            s.close()
    raise err or OSError("нет публичного адреса")


def pump(a, b, idle=TUNNEL_IDLE):
    """Гонять байты в обе стороны, пока одна не закроет или не замолчит на idle секунд."""
    pair = {a: b, b: a}
    for s in pair:
        s.settimeout(60)
    try:
        while True:
            ready, _, _ = select.select(list(pair), [], [], idle)
            if not ready:
                return
            for s in ready:
                data = s.recv(65536)
                if not data:
                    return
                pair[s].sendall(data)
    except OSError:
        return


def mac_track(cid, **kw):
    t = mac["tasks"].setdefault(cid, {"t": time.time()})
    t.update(kw)
    for k in sorted(mac["tasks"], key=lambda k: mac["tasks"][k]["t"])[:-30]:
        mac["tasks"].pop(k)


def ruki_ok(r):
    """Действие «Рук mini» из запроса: {"tool", "args"} или None. Что внутри, проверяет сама программа на Mac."""
    x = r.get("ruki")
    if not isinstance(x, dict) or not re.fullmatch(r"[a-z_]{3,40}", str(x.get("tool"))) or not isinstance(x.get("args", {}), dict):
        return None
    return {"tool": x["tool"], "args": x.get("args", {})}


def mac_pending(item, src):
    """Задача ждёт кнопку владельца. Вызывать под cv."""
    for k in [k for k, p in mac["pending"].items() if time.time() - p["ts"] > CONFIRM_TTL]:
        mac["pending"].pop(k)
        mac_track(k, state="кнопка устарела")
    tok = secrets.token_hex(8)
    mac["pending"][item["id"]] = {**item, "token": tok}
    mac["done"].append({"kind": "confirm", "id": item["id"], "token": tok, "text": item["text"], "chat": item["chat"], "src": src})
    mac_track(item["id"], state="ждёт кнопку «Выполнять» в Telegram", text=item["text"], src=src, confirm=True)


def mac_finish(cid, ok, text, task="", chat=""):
    if mac["tasks"].get(cid, {}).get("quiet"):   # ответ ждёт mac_cmd.py run
        mac_track(cid, state="готово" if ok else "не получилось", ok=ok, answer=text, files=mac["files"].pop(cid, []))
        cv.notify_all()
        return
    mac["done"].append({"kind": "result", "id": cid, "ok": ok, "task": task, "chat": chat, "text": text,
                        "src": mac["tasks"].get(cid, {}).get("src", ""), "files": mac["files"].pop(cid, [])})
    mac_track(cid, state="готово" if ok else "не получилось", ok=ok, answer=text)


def file_name(raw):
    """Имя файла от Mac → безопасное: без папок и служебных знаков, с разрешённым расширением. "" — не годится."""
    name = os.path.basename(urllib.parse.unquote(raw or "").replace("\\", "/")).strip()
    name = re.sub(r"[^\w.() -]+", "_", name)[-120:].lstrip(".")
    return name if name.lower().endswith(MAC_FILE_EXT) else ""


def files_clean():
    """Файлы от Mac старше MAC_FILE_DAYS дней — удалить: бот их уже отправил."""
    try:
        for d in os.listdir(MAC_FILES):
            p = os.path.join(MAC_FILES, d)
            if os.path.isdir(p) and time.time() - os.path.getmtime(p) > MAC_FILE_DAYS * 86400:
                shutil.rmtree(p, ignore_errors=True)
    except OSError:
        pass


def mac_online():
    m = mac
    if m["running"] and time.time() - m["running"]["since"] < MAC_BUSY_MAX:
        return True
    return bool(m["seen"]) and time.time() - m["seen"] < POLL_WAIT + 35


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

    def tunnel(self):
        """Claude на Mac → сервер → Anthropic. Ответ 101, потом сырой поток в обе стороны (С-308)."""
        if not self.keyed():
            return self.send(403)
        host = self.headers.get("X-Tunnel-Host", "")
        try:
            port = int(self.headers.get("X-Tunnel-Port") or 443)
        except ValueError:
            port = 0
        if not tunnel_allowed(host, port):
            return self.send(403, {"ok": False, "text": "Через сервер — только адреса Anthropic, порт 443."})
        if not tunnels.acquire(blocking=False):
            return self.send(429, {"ok": False, "text": "Слишком много соединений сразу."})
        try:
            try:
                up = tunnel_connect(host, port)
            except OSError as e:
                return self.send(502, {"ok": False, "text": f"Сервер не достучался до {host}: {e}"})
            self.close_connection = True
            with up:
                self.wfile.write(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: clodex-tunnel\r\nConnection: Upgrade\r\n\r\n")
                pump(self.connection, up)
        finally:
            tunnels.release()

    def mac_file(self):
        """Файл от Mac к задаче, которую он сейчас выполняет (С-312): фото, лист-превью. Ответ — {"ok", "text"}."""
        if not self.keyed():
            return self.send(403)
        cid = str(self.headers.get("X-Task-Id", ""))
        name = file_name(self.headers.get("X-File-Name", ""))
        n = int(self.headers.get("Content-Length") or 0)
        with cv:
            running = bool(mac["running"]) and mac["running"]["id"] == cid
            count = len(mac["files"].get(cid, []))
        if not running:
            return self.send(409, {"ok": False, "text": "Задача не выполняется — файл не принят."})
        if not name:
            return self.send(400, {"ok": False, "text": "Такой тип файла не принимаю."})
        if n <= 0 or n > MAC_FILE_SIZE:
            return self.send(413, {"ok": False, "text": f"Файл пустой или больше {MAC_FILE_SIZE // 2**20} МБ."})
        if count >= MAC_FILE_MAX:
            return self.send(429, {"ok": False, "text": f"Больше {MAC_FILE_MAX} файлов к одной задаче не принимаю."})
        files_clean()
        d = os.path.join(MAC_FILES, re.sub(r"\W", "_", cid)[:40] or "_")
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, f"{count + 1:02d}_{name}")
        left = n
        with open(path, "wb") as f:
            while left:
                chunk = self.rfile.read(min(left, 1 << 20))
                if not chunk:
                    break
                f.write(chunk)
                left -= len(chunk)
        if left:
            os.remove(path)
            return self.send(400, {"ok": False, "text": "Файл пришёл не целиком."})
        with cv:
            if not (mac["running"] and mac["running"]["id"] == cid):
                os.remove(path)
                return self.send(409, {"ok": False, "text": "Задача уже закончилась — файл не принят."})
            mac["files"].setdefault(cid, []).append(path)
        return self.send(200, {"ok": True})

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise ValueError("too big")
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        global last_seen
        if self.path == "/mac/poll":
            if not self.keyed():
                return self.send(403)
            deadline = time.time() + POLL_WAIT
            with cv:
                mac["seen"] = time.time()
                if mac["running"]:   # Mac снова спрашивает — прошлую задачу он бросил (перезапуск)
                    run = mac["running"]
                    mac_finish(run["id"], False, "Mac перезапустился посреди задачи — она не доделана. Повторите, если нужно.",
                               run["text"], run["chat"])
                    mac["running"] = None
                while not mac["queue"] and time.time() < deadline:
                    cv.wait(deadline - time.time())
                mac["seen"] = time.time()
                if not mac["queue"]:
                    return self.send(204)
                t = mac["queue"].pop(0)
                mac["running"] = {"id": t["id"], "text": t["text"], "chat": t["chat"], "since": time.time()}
                mac_track(t["id"], state="выполняется")
                return self.send(200, {"id": t["id"], "text": t["text"], "ts": t["ts"], "confirmed": bool(t.get("confirmed")),
                                       **({"ruki": t["ruki"]} if t.get("ruki") else {})})
        if self.path == "/mac/code":
            if not self.keyed():
                return self.send(403)
            try:
                raw = open(MAC_CODE, "rb").read()
            except OSError:
                return self.send(404)
            return self.send(200, {"sha": hashlib.sha256(raw).hexdigest(), "body": raw.decode("utf-8")})
        if self.path == "/mac/tunnel":
            return self.tunnel()
        if self.path == "/mac/done" and self.local():
            with cv:
                out, mac["done"] = mac["done"], []
            return self.send(200, out)
        if self.path.startswith("/mac/wait") and self.local():
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            cid = (q.get("id") or [""])[0]
            deadline = time.time() + min(110, max(1, int((q.get("sec") or ["100"])[0])))
            with cv:
                t = mac["tasks"].get(cid)
                if not t:
                    return self.send(404, {"ok": False, "text": f"Задачи {cid} нет."})
                while "answer" not in t and time.time() < deadline:
                    cv.wait(deadline - time.time())
                if "answer" not in t:
                    t["quiet"] = False   # дальше — обычным сообщением владельцу
                    return self.send(200, {"wait": True})
                return self.send(200, {"ok": t["ok"], "text": t["answer"], "files": t.get("files", [])})
        if self.path.startswith("/mac/task") and self.local():
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            cid = (q.get("id") or [""])[0]
            with cv:
                if cid:
                    t = mac["tasks"].get(cid)
                    return self.send(200 if t else 404, {"id": cid, **t} if t else {"text": f"Задачи {cid} нет (служба перезапускалась или id неверный)."})
                last = sorted(mac["tasks"].items(), key=lambda kv: -kv[1]["t"])[:5]
                return self.send(200, [{"id": k, **v} for k, v in last])
        if self.path == "/mac/status" and self.local():
            with cv:
                run = mac["running"]
                return self.send(200, {"online": mac_online(), "ago": round(time.time() - mac["seen"]) if mac["seen"] else None,
                                       "running": run and {"id": run["id"], "text": run["text"][:200],
                                                           "min": round((time.time() - run["since"]) / 60)},
                                       "queued": len(mac["queue"])})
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
        if self.path == "/mac/result":
            if not self.keyed():
                return self.send(403)
            r = self.body()
            with cv:
                run = mac["running"] if mac["running"] and mac["running"]["id"] == str(r.get("id")) else None
                mac_finish(str(r.get("id")), bool(r.get("ok")), str(r.get("text", ""))[:20000],
                           run["text"] if run else "", run["chat"] if run else "")
                if run:
                    mac["running"] = None
                mac["seen"] = time.time()
            return self.send(200, {"ok": True})
        if self.path == "/mac/file":
            return self.mac_file()
        if self.path == "/mac/ask":
            if not self.keyed():
                return self.send(403)
            r = self.body()
            text, act = str(r.get("text") or "").strip()[:2000], ruki_ok(r)
            if not text or not act:
                return self.send(400, {"ok": False, "text": "Нет текста или действия."})
            with cv:
                if sum(1 for p in mac["pending"].values() if time.time() - p["ts"] < CONFIRM_TTL) >= PENDING_MAX:
                    return self.send(429, {"ok": False, "text": "Слишком много кнопок уже ждёт ответа."})
                cid = "m" + str(next(ids))
                mac_pending({"id": cid, "text": text, "ts": time.time(), "chat": "", "confirmed": False, "ruki": act},
                            "Руки mini, " + str(r.get("src") or "MCP")[:30])
            return self.send(200, {"ok": True, "id": cid, "confirm": True})
        if self.path == "/mac/notify":
            if not self.keyed():
                return self.send(403)
            r = self.body()
            text = str(r.get("text") or "").strip()[:2000]
            if not text:
                return self.send(400, {"ok": False, "text": "Пусто."})
            with cv:
                mac["done"].append({"kind": "result", "id": "", "ok": bool(r.get("ok")), "task": "", "chat": "", "text": text, "src": "", "files": []})
            return self.send(200, {"ok": True})
        if self.path == "/mac/enqueue" and self.local():
            r = self.body()
            text = str(r.get("text") or "").strip()[:8000]
            if not text:
                return self.send(400, {"ok": False, "text": "Пустая задача."})
            with cv:
                if not mac_online():
                    ago = time.strftime("в %H:%M %d.%m", time.localtime(mac["seen"])) if mac["seen"] else "ни разу с запуска службы"
                    return self.send(503, {"ok": False, "text": f"Mac не на связи (последний раз {ago}): программа «Не спать» "
                                           "закрыта или Mac выключен. Задачу не отправил."})
                cid = "m" + str(next(ids))
                item = {"id": cid, "text": text, "ts": time.time(), "chat": str(r.get("chat") or ""), "confirmed": False}
                src = str(r.get("src") or "бот")[:40]
                if ruki_ok(r):
                    item["ruki"] = ruki_ok(r)
                if r.get("confirm"):
                    mac_pending(item, src)
                    return self.send(200, {"ok": True, "id": cid, "confirm": True})
                mac["queue"].append(item)
                mac_track(cid, state="в очереди", text=text, src=src, confirm=False, quiet=bool(r.get("quiet") and item.get("ruki")))
                ahead = len(mac["queue"]) - 1 + (1 if mac["running"] else 0)
                cv.notify_all()
            return self.send(200, {"ok": True, "id": cid, "ahead": ahead})
        if self.path == "/mac/confirm" and self.local():
            r = self.body()
            cid = str(r.get("id") or "")
            with cv:
                p = mac["pending"].get(cid)
                if not p or not hmac.compare_digest(str(r.get("token") or "").encode(), p["token"].encode()):
                    return self.send(404, {"ok": False, "text": "Эта кнопка уже не действует."})
                mac["pending"].pop(cid)
                if not r.get("ok"):
                    mac_track(cid, state="отменено владельцем")
                    return self.send(200, {"ok": True, "text": "❌ Отменено, Mac ничего не делал."})
                if time.time() - p["ts"] > CONFIRM_TTL:
                    mac_track(cid, state="кнопка устарела")
                    return self.send(410, {"ok": False, "text": "Кнопка устарела (прошло больше 30 минут) — попросите ещё раз."})
                if not mac_online():
                    mac_track(cid, state="не отправлено: Mac не на связи")
                    return self.send(503, {"ok": False, "text": "Mac не на связи — задачу не отправил. Проверьте, что Mac включён и в интернете, и попросите ещё раз."})
                mac["queue"].append({**{k: v for k, v in p.items() if k != "token"}, "ts": time.time(), "confirmed": True})
                mac_track(cid, state="подтверждено, в очереди")
                cv.notify_all()
            return self.send(200, {"ok": True, "text": "✅ Подтверждено — Mac выполняет, ответ придёт сюда."})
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
