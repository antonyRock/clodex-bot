#!/usr/bin/env python3
"""Агент дома: выполняет команды бота на домашнем роутере Netcraze / Keenetic.
Работает на самом роутере (Entware, router/install.sh) или на Mac в домашней сети.

Сам спрашивает у сервера по HTTPS «есть ли команды» (router_relay.py на сервере), выполняет их через
API роутера (http://<роутер>/rci/) и возвращает ответ. Входящих подключений к Mac нет.

Умеет только перечисленное в ACTIONS: список устройств, закрыть / открыть интернет устройству (в том числе
на время), ограничить скорость. Произвольные команды роутеру не выполняет.

Настройки — переменные окружения (их задаёт файл автозапуска launchd):
  ROUTER_RELAY   адрес посредника, например https://<домен>/api/router
  ROUTER_URL     адрес роутера, по умолчанию http://192.168.1.1
  ROUTER_SECRETS файл доступов (Markdown): раздел «## Домашний роутер Netcraze…» с «вход `логин` · пароль `…`»
                 и строкой «ключ агента роутера: `…`» — секреты не копируются в другие файлы
  ROUTER_KEY_FILE файл с ключом посредника (вместо строки в файле доступов; так на роутере)
  ROUTER_DEVICES таблица устройств (Markdown, колонки: Имя в роутере | Что это | Чьё | Как подключено | MAC);
                 на роутере её присылает сервер вместе с командой
  ROUTER_STATE   папка для таймеров (по умолчанию ~/Library/Application Support/router-agent)
  UROKI          программа режима уроков (router/uroki.sh), по умолчанию /opt/bin/uroki
Проверка без сервера: router_agent.py --local devices | block <устройство> 5 | unblock <устройство> …
"""
import hashlib, http.cookiejar, json, os, re, socket, subprocess, sys, time, urllib.error, urllib.request

RELAY = os.environ.get("ROUTER_RELAY", "").rstrip("/")
WHO = os.environ.get("ROUTER_WHO", "Mac")   # кто выполняет команды: «Mac» или «Роутер» — для ответов
ROUTER = os.environ.get("ROUTER_URL", "http://192.168.1.1").rstrip("/")
SECRETS = os.path.expanduser(os.environ.get("ROUTER_SECRETS", ""))
DEVICES = os.path.expanduser(os.environ.get("ROUTER_DEVICES", ""))
STATE = os.path.expanduser(os.environ.get("ROUTER_STATE", "~/Library/Application Support/router-agent"))
TIMERS = os.path.join(STATE, "timers.json")
KEY_FILE = os.environ.get("ROUTER_KEY_FILE", "")
UROKI = os.environ.get("UROKI", "/opt/bin/uroki")
CMD_DEVICES = {}   # таблица устройств, присланная сервером с последней командой
SYN = {"телевизор": "tv", "телек": "tv", "телевизора": "tv", "тв": "tv", "телевизору": "tv"}


def log(*a):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), *a, flush=True)


def relay_key():
    if KEY_FILE:
        return open(KEY_FILE).read().strip()
    return secrets()[2]


def secrets():
    txt = open(SECRETS, encoding="utf-8").read()
    sec = txt.split("## Домашний роутер Netcraze", 1)[1].split("\n## ", 1)[0]
    m = re.search(r"вход `([^`]+)` · пароль `([^`]+)`", sec)
    k = re.search(r"ключ агента роутера: `([^`]+)`", sec)
    return m.group(1), m.group(2), (k.group(1) if k else "")


# ---------- роутер ----------
class Router:
    def __init__(self):
        self.op = None

    def login(self):
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        if ROUTER.startswith("http://127.0.0.1:79"):
            return   # на самом роутере местный API работает без входа
        try:
            self.op.open(ROUTER + "/auth", timeout=10)
            return
        except urllib.error.HTTPError as e:
            if e.code != 401:
                raise
            realm, ch = e.headers["X-NDM-Realm"], e.headers["X-NDM-Challenge"]
        user, pw, _ = secrets()
        md5 = hashlib.md5(f"{user}:{realm}:{pw}".encode()).hexdigest()
        body = json.dumps({"login": user, "password": hashlib.sha256((ch + md5).encode()).hexdigest()}).encode()
        self.op.open(urllib.request.Request(ROUTER + "/auth", data=body, headers={"Content-Type": "application/json"}), timeout=10)

    def _call(self, req):
        for attempt in (1, 2):
            if self.op is None:
                self.login()
            try:
                return json.loads(self.op.open(req, timeout=15).read() or b"null")
            except urllib.error.HTTPError as e:
                if e.code == 401 and attempt == 1:
                    self.op = None
                    continue
                raise

    def get(self, path):
        return self._call(urllib.request.Request(ROUTER + "/rci/" + path))

    def cli(self, *commands):
        """Команды CLI роутера; возвращает сообщения, при ошибке — исключение."""
        body = json.dumps([{"parse": c} for c in commands]).encode()
        res = self._call(urllib.request.Request(ROUTER + "/rci/", data=body, headers={"Content-Type": "application/json"}))
        msgs = []
        for c, r in zip(commands, res):
            for s in (r.get("parse") or {}).get("status", []):
                if s.get("status") == "error":
                    raise RuntimeError(f"роутер не принял «{c}»: {s.get('message')}")
                msgs.append(s.get("message", ""))
        return msgs


R = Router()


# ---------- устройства ----------
def device_table():
    """MAC → (имя в таблице, что это, чьё) из таблицы устройств в досье."""
    if CMD_DEVICES:
        return {m.lower(): tuple(v) for m, v in CMD_DEVICES.items()}
    out = {}
    try:
        for line in open(DEVICES, encoding="utf-8"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 5 and re.fullmatch(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", cells[4].split()[0].lower()):
                out[cells[4].split()[0].lower()] = (cells[0], cells[1], cells[2])
    except OSError:
        pass
    return out


def my_ip():
    if ROUTER.startswith("http://127.0.0.1"):
        return ""   # агент на самом роутере — «своего» устройства в сети нет
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((ROUTER.split("//")[1].split(":")[0].split("/")[0], 80))
        return s.getsockname()[0]
    finally:
        s.close()


def hosts():
    tbl = device_table()
    me = my_ip()
    out = []
    for h in R.get("show/ip/hotspot").get("host", []):
        mac = h["mac"].lower()
        rname = re.sub(r" - Home network - .*$", "", h.get("name") or "") or h.get("hostname") or ""
        t = tbl.get(mac, ("", "", ""))
        sh = h.get("traffic-shape") or {}
        out.append({
            "mac": mac, "ip": h.get("ip") or "", "name": rname, "hostname": h.get("hostname") or "",
            "what": t[1], "whose": t[2], "online": bool(h.get("active")) and h.get("link") == "up",
            "denied": h.get("access") == "deny", "rate": sh.get("rx") or 0,
            "wired": not h.get("ssid"), "self": (h.get("ip") == me), "registered": bool(h.get("registered")),
        })
    return out


def label(h):
    s = h["name"] or h["hostname"] or h["mac"]
    if h["what"]:
        s += f" — {h['what']}"
    return s


def resolve(q):
    """Устройство по MAC, адресу или части имени. Возвращает список хостов: у одного устройства их бывает
    несколько (ТВ по кабелю и по Wi-Fi — разные MAC с одним именем) — команда применяется ко всем."""
    q0 = q.strip().lower()
    q1 = SYN.get(q0, q0)
    hs = hosts()
    for key in ("mac", "ip"):
        hit = [h for h in hs if h[key] == q0]
        if hit:
            return hit
    hit = [h for h in hs if q0 in (h["name"].lower(), h["hostname"].lower())]
    if not hit:
        hit = [h for h in hs if any(q1 in (h[k] or "").lower() for k in ("name", "hostname", "what", "whose"))]
    if not hit:   # по словам: «ноутбук жены», «телевизор в зале» — каждое слово (без окончания) где-то в описании
        words = [SYN.get(w, w) for w in re.findall(r"\w+", q0)]
        stems = [w if len(w) <= 3 else w[:max(3, len(w) - 1)] for w in words]
        hit = [h for h in hs if all(st in " ".join((h[k] or "").lower() for k in ("name", "hostname", "what", "whose")) for st in stems)]
    if not hit:
        raise LookupError(f"Не нашёл устройство «{q}». Посмотрите список: devices.")
    if len({h["name"] for h in hit}) == 1 and hit[0]["name"] and not re.fullmatch(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", hit[0]["name"]) \
            and len({h["what"] for h in hit if h["what"]}) <= 2 and not hit[0]["name"].startswith("lwip"):
        return hit   # одно устройство с несколькими MAC (кабель + Wi-Fi)
    if len(hit) > 1:
        online = [h for h in hit if h["online"]]
        if len(online) == 1:
            return online
    if len(hit) == 1:
        return hit
    lst = "\n".join(f"• {label(h)} · {h['mac']}{' · в сети' if h['online'] else ''}" for h in hit[:12])
    raise LookupError(f"Под «{q}» подходит несколько устройств — уточните (можно MAC):\n{lst}")


def names(hs):
    return label(hs[0]) + (f" (адресов: {len(hs)} — кабель и Wi-Fi)" if len(hs) > 1 else "")


def register(hs):
    """Записать новые устройства в список известных: без этого роутер не принимает ни запрет, ни скорость
    («host is unregistered»). Имя — в том же виде, что даёт сам роутер; hosts() хвост с датой отрезает."""
    new = [h for h in hs if not h["registered"]]
    if new:
        stamp = time.strftime("%Y-%m-%d %H:%M")
        name = lambda h: re.sub(r"[^\w.:-]", "_", h["name"] or h["hostname"] or h["mac"])[:32]
        R.cli(*[f'known host "{name(h)} - Home network - {stamp}" {h["mac"]}' for h in new])


def confirm(hs, ok, what):
    """Перечитать роутер: команда принята — ещё не значит, что ограничение стоит."""
    now = {h["mac"]: h for h in hosts()}
    bad = [h["mac"] for h in hs if not (h["mac"] in now and ok(now[h["mac"]]))]
    if bad:
        raise RuntimeError(f"команда принята, но {what} не видно у {', '.join(bad)}")


def private_note(hs):
    """Частный адрес Wi-Fi (второй бит первого байта MAC): устройство его сменит — ограничение слетит."""
    if any(int(h["mac"][:2], 16) & 2 for h in hs):
        return ("\n⚠️ У устройства частный адрес Wi-Fi. Сменит адрес — ограничение перестанет действовать. Чтобы держалось, "
                "выключите на нём «Частный адрес Wi-Fi» для домашней сети.")
    return ""


# ---------- таймеры ----------
def load_timers():
    try:
        return json.load(open(TIMERS))
    except (OSError, ValueError):
        return {}


def save_timers(t):
    os.makedirs(STATE, exist_ok=True)
    json.dump(t, open(TIMERS, "w"), ensure_ascii=False, indent=1)


def parse_until(args):
    """[] → None; ['30'] → через 30 мин; ['до', '22:00'] или ['22:00'] → до этого времени (завтра, если уже прошло)."""
    a = [x for x in args if x.lower() not in ("до", "на", "мин", "минут", "минуты")]
    if not a:
        return None
    x = a[0]
    if re.fullmatch(r"\d{1,4}", x):
        return time.time() + int(x) * 60
    m = re.fullmatch(r"(\d{1,2})[:.](\d{2})", x)
    if m:
        lt = time.localtime()
        ts = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, int(m.group(1)), int(m.group(2)), 0, 0, 0, -1))
        return ts if ts > time.time() else ts + 86400
    raise ValueError(f"Не понял срок «{' '.join(args)}»: нужно число минут или время вида 22:00.")


def hhmm(ts):
    d = time.localtime(ts)
    return time.strftime("%H:%M", d) + ("" if d.tm_yday == time.localtime().tm_yday else time.strftime(" %d.%m", d))


def check_timers():
    t = load_timers()
    due = [m for m, ts in t.items() if ts <= time.time()]
    for mac in due:
        try:
            R.cli(f"ip hotspot host {mac} permit", "system configuration save")
            log("таймер: интернет возвращён", mac)
            t.pop(mac)
        except Exception as e:
            log("таймер: ошибка", mac, e)
    if due:
        save_timers(t)


# ---------- действия ----------
def act_devices(args):
    hs = hosts()
    timers = load_timers()
    on = sorted([h for h in hs if h["online"]], key=lambda h: label(h).lower())
    off_restr = [h for h in hs if not h["online"] and (h["denied"] or h["rate"])]
    lines = [f"🏠 В сети {len(on)} из {len(hs)} известных устройств:"]
    for h in on + off_restr:
        s = f"{'🟢' if h['online'] else '⚪'} {label(h)} · {h['ip'] or '—'} · {'кабель' if h['wired'] else 'Wi-Fi'}"
        if h["denied"]:
            s += " · 🚫 интернет закрыт" + (f" до {hhmm(timers[h['mac']])}" if h["mac"] in timers else "")
        if h["rate"]:
            s += f" · 🐢 {h['rate'] / 1024:g} Мбит/с"
        if h["self"]:
            s += " · (этот Mac — связь с ботом)"
        lines.append(s + f" · {h['mac']}")
    return "\n".join(lines)


def act_status(args):
    hs = hosts()
    timers = load_timers()
    r = [h for h in hs if h["denied"] or h["rate"]]
    ur = uroki_state()
    if not r and not ur["macs"]:
        return f"✅ {WHO} на связи. Ограничений нет: всем устройствам интернет открыт."
    lines = [f"✅ {WHO} на связи. Действуют ограничения:"]
    for h in hs:
        if h["mac"] in ur["macs"]:
            lines.append(f"• {label(h)} — 📚 режим уроков (открыто только: {', '.join(ur['domains']) or 'ничего'})")
    for h in r:
        s = f"• {label(h)}"
        if h["denied"]:
            s += " — 🚫 интернет закрыт" + (f" до {hhmm(timers[h['mac']])}" if h["mac"] in timers else " (до снятия)")
        if h["rate"]:
            s += f" — 🐢 {h['rate'] / 1024:g} Мбит/с"
        lines.append(s)
    return "\n".join(lines)


def need(args, n, usage):
    if len(args) < n:
        raise ValueError("Нужно: " + usage)


def act_block(args):
    need(args, 1, "block <устройство> [минут | до 22:00]")
    hs = resolve(args[0])
    if any(h["self"] for h in hs):
        raise PermissionError("Это сам Mac, через который бот управляет роутером, — ему интернет не закрываю, иначе связь пропадёт.")
    until = parse_until(args[1:])
    register(hs)
    R.cli(*[f"ip hotspot host {h['mac']} deny" for h in hs], "system configuration save")
    t = load_timers()
    for h in hs:
        if until:
            t[h["mac"]] = until
        else:
            t.pop(h["mac"], None)
    save_timers(t)
    confirm(hs, lambda h: h["denied"], "запрета")
    return (f"🚫 Интернет закрыт: {names(hs)}" + (f" — до {hhmm(until)}, потом откроется сам." if until else " — до снятия.")
            + private_note(hs))


def act_unblock(args):
    need(args, 1, "unblock <устройство>")
    hs = resolve(args[0])
    known = [h for h in hs if h["registered"]]   # незарегистрированному интернет закрыт быть не может
    if known:
        R.cli(*[f"ip hotspot host {h['mac']} permit" for h in known], "system configuration save")
    t = load_timers()
    if any([t.pop(h["mac"], None) for h in hs]):
        save_timers(t)
    return f"✅ Интернет открыт: {names(hs)}"


def act_limit(args):
    need(args, 2, "limit <устройство> <Мбит/с>")
    hs = resolve(args[0])
    if any(h["self"] for h in hs):
        raise PermissionError("Это сам Mac, через который бот управляет роутером, — его не ограничиваю.")
    mbit = float(args[1].replace(",", "."))
    if not 0.064 <= mbit <= 1000:
        raise ValueError("Скорость — от 0,064 до 1000 Мбит/с.")
    register(hs)
    R.cli(*[f"ip traffic-shape host {h['mac']} rate {int(mbit * 1024)}" for h in hs], "system configuration save")
    confirm(hs, lambda h: h["rate"], "ограничения скорости")
    return f"🐢 Скорость ограничена до {mbit:g} Мбит/с: {names(hs)}" + private_note(hs)


def act_unlimit(args):
    need(args, 1, "unlimit <устройство>")
    hs = resolve(args[0])
    cmds = [f"no ip traffic-shape host {h['mac']}" for h in hs if h["rate"]]
    if cmds:
        R.cli(*cmds, "system configuration save")
    return f"✅ Ограничение скорости снято: {names(hs)}"


def uroki_state():
    if not os.path.exists(UROKI):
        return {"domains": [], "macs": []}
    out = subprocess.run([UROKI, "list"], capture_output=True, text=True, timeout=20).stdout
    d = re.search(r"domains: (.*)", out)
    m = re.search(r"macs: (.*)", out)
    return {"domains": (d.group(1).split() if d else []), "macs": (m.group(1).split() if m else [])}


def uroki(*a):
    if not os.path.exists(UROKI):
        raise PermissionError("Режим уроков есть только у агента на роутере.")
    r = subprocess.run([UROKI, *a], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise ValueError((r.stdout + r.stderr).strip() or "режим уроков: ошибка")
    return r.stdout


def act_uroki(args):
    """uroki on|off <устройство> · uroki add|del <сайт> · uroki list · uroki log [N]"""
    need(args, 1, "uroki on|off <устройство> | add|del <сайт> | list | log")
    sub = args[0].lower()
    if sub in ("on", "off", "вкл", "выкл"):
        need(args, 2, f"uroki {sub} <устройство>")
        hs = resolve(args[1])
        on = sub in ("on", "вкл")
        for h in hs:
            uroki("on" if on else "off", h["mac"])
        st = uroki_state()
        if on:
            return (f"📚 Режим уроков включён: {names(hs)}. Открыто только: {', '.join(st['domains']) or 'ничего'} "
                    "(с поддоменами). Shadowrocket и другие VPN на устройстве в этом режиме работать не будут.")
        return f"✅ Режим уроков выключен: {names(hs)} — интернет как обычно."
    if sub in ("add", "del"):
        need(args, 2, f"uroki {sub} <сайт>")
        uroki(sub, args[1])
        st = uroki_state()
        return ("✅ Сайт разрешён" if sub == "add" else "🗑 Сайт убран") + f". Сейчас открыто: {', '.join(st['domains']) or 'ничего'}."
    if sub == "list":
        st = uroki_state()
        hs = {h["mac"]: h for h in hosts()}
        who = [label(hs[m]) if m in hs else m for m in st["macs"]]
        return (f"📚 Разрешённые сайты: {', '.join(st['domains']) or 'нет'}\n"
                f"Режим включён: {', '.join(who) or 'ни у кого'}")
    if sub == "log":
        n = args[1] if len(args) > 1 and args[1].isdigit() else "30"
        st = uroki_state()
        noise = ("apple.com", "icloud.com", "apple-cloudkit.com", "mzstatic.com", "aaplimg.com", "apple-dns.net",
                 "clients1.google.com", "gstatic.com")   # фоновые службы системы — не то, что открывал человек
        out = [d for d in uroki("log", "300").split() if d and not any(d == x or d.endswith("." + x) for x in noise)]
        out = out[-int(n):]
        if not out:
            return "Пока никто в режиме уроков ничего не открывал."
        allowed = lambda d: any(d == a or d.endswith("." + a) for a in st["domains"])
        lines = [("✅ " if allowed(d) else "🚫 ") + d for d in out]
        return "Последние адреса, которые открывали в режиме уроков (🚫 — закрыто):\n" + "\n".join(lines)
    raise ValueError("Есть: uroki on|off <устройство>, add|del <сайт>, list, log")


ACTIONS = {"uroki": act_uroki, "devices": act_devices, "status": act_status, "block": act_block, "unblock": act_unblock,
           "limit": act_limit, "unlimit": act_unlimit}


def run(action, args):
    f = ACTIONS.get(action)
    if not f:
        return False, f"Неизвестная команда «{action}». Есть: {', '.join(ACTIONS)}."
    try:
        return True, f(args)
    except (LookupError, ValueError, PermissionError) as e:
        return False, str(e)
    except Exception as e:
        log("ошибка", action, args, repr(e))
        return False, f"Роутер не ответил или не принял команду: {e}"


# ---------- связь с сервером ----------
def relay_loop():
    key = relay_key()
    if not RELAY or not key:
        sys.exit("Нет ROUTER_RELAY или строки «ключ агента роутера» в файле доступов.")
    hdr = {"X-Router-Key": key, "User-Agent": "router-agent/1"}
    pause = 0
    log("старт, сервер:", RELAY)
    while True:
        try:
            check_timers()
        except Exception as e:
            log("таймеры:", e)
        try:
            r = urllib.request.urlopen(urllib.request.Request(RELAY + "/poll", headers=hdr), timeout=40)
            pause = 0
            if r.status == 204:
                continue
            cmd = json.loads(r.read())
            if time.time() - float(cmd.get("ts") or time.time()) > 50:
                continue   # бот уже не ждёт — не выполнять с опозданием
            global CMD_DEVICES
            CMD_DEVICES = cmd.get("devices") or {}
            ok, text = run(cmd.get("action"), [str(x) for x in cmd.get("args") or []])
            log("команда", cmd.get("action"), cmd.get("args"), "→", "ok" if ok else "отказ")
            body = json.dumps({"id": cmd["id"], "ok": ok, "text": text}, ensure_ascii=False).encode()
            urllib.request.urlopen(urllib.request.Request(RELAY + "/result", data=body,
                                   headers={**hdr, "Content-Type": "application/json"}), timeout=20)
        except Exception as e:
            pause = min(60, pause * 2 or 5)
            log("связь:", repr(e), f"— пауза {pause} с")
            time.sleep(pause)


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--local":
        ok, text = run(sys.argv[2], sys.argv[3:])
        print(text)
        sys.exit(0 if ok else 1)
    relay_loop()
