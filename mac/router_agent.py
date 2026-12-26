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
  TCPDUMP        программа записи запросов адресов (opkg install tcpdump), по умолчанию ищется в /opt/sbin, /opt/bin
  WATCH_IFACE    сеть дома, где слушать запросы, по умолчанию br0
Проверка без сервера: router_agent.py --local devices | block <устройство> 5 | unblock <устройство> …

Слежка за сайтами (С-311, 2026-12-25): для устройств из списка (watch on <устройство>) агент записывает, какие адреса
сайтов они спрашивают у роутера (DNS-запросы, пассивно через tcpdump: интернет устройства от этого не зависит —
запись упала, сайты открываются как обычно). Журнал — на флешке, в ROUTER_STATE/dns/, не дольше 7 дней.
Открыли YouTube — событие для бота (events), не чаще раза в 30 минут на устройство; «что открывал» — history.
"""
import hashlib, http.cookiejar, json, os, re, shutil, socket, subprocess, sys, threading, time, urllib.error, urllib.request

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


# ---------- слежка за сайтами (С-311) ----------
WATCH_FILE = os.path.join(STATE, "watch.json")   # {"devices": {метка: [MAC и имена]}, "sent": {метка|что: ts}, "alerts": [...]}
DNS_DIR = os.path.join(STATE, "dns")              # ГГГГ-ММ-ДД.tsv (дата по UTC): ts, MAC, метка, адрес
DNS_KEEP_DAYS = 7
ALERT_GAP = 30 * 60                               # не чаще одного сообщения за 30 минут на устройство
ALERT_KEEP = 20                                   # бот не забирал — копим не больше стольких
DEDUP = 60                                        # тот же адрес с того же устройства чаще раза в минуту не пишем
IFACE = os.environ.get("WATCH_IFACE", "br0")
WATCH_WHAT = {"YouTube": ("youtube.com", "youtu.be", "googlevideo.com", "ytimg.com", "youtubei.googleapis.com",
                          "youtube-nocookie.com", "yt.be")}
WATCH_ICON = {"YouTube": "📺"}
NOISE = ("apple.com", "icloud.com", "apple-cloudkit.com", "mzstatic.com", "aaplimg.com", "apple-dns.net", "icloud-content.com",
         "clients1.google.com", "gstatic.com", "in-addr.arpa", "ip6.arpa", "local")   # фоновые службы — не то, что открывал человек
TZ_OFF = None      # смещение часового пояса владельца от UTC, секунд, — присылает сервер с командой (для «ЧЧ:ММ»)
QLINE = re.compile(r"^(\d+)(?:\.\d+)? ([0-9a-f]{2}(?::[0-9a-f]{2}){5}) > .*? (?:A|AAAA|HTTPS|Type65)\? (\S+?)\.? \(")
wlock = threading.RLock()
sniff = {"proc": None, "macs": {}, "keys": None, "err": "", "tick": 0.0, "seen": {}, "started": 0.0}


def tcpdump_path():
    for p in (os.environ.get("TCPDUMP", ""), "/opt/sbin/tcpdump", "/opt/bin/tcpdump"):
        if p and os.access(p, os.X_OK):
            return p
    return shutil.which("tcpdump") or ""


def local_hm(ts):
    if TZ_OFF is not None:
        return time.strftime("%H:%M", time.gmtime(ts + TZ_OFF))
    return time.strftime("%H:%M", time.localtime(ts))


def what_of(dom):
    for what, sfx in WATCH_WHAT.items():
        if any(dom == s or dom.endswith("." + s) for s in sfx):
            return what
    return ""


def base_domain(dom):
    """rr3---sn-abc.googlevideo.com → googlevideo.com; school.mos.ru → mos.ru; bbc.co.uk → bbc.co.uk."""
    p = dom.split(".")
    if len(p) >= 3 and len(p[-1]) == 2 and p[-2] in ("co", "com", "org", "net", "gov", "edu", "ac", "msk", "spb"):
        return ".".join(p[-3:])
    return ".".join(p[-2:])


def parse_query(line):
    """Строка tcpdump → (ts, MAC, адрес) или None."""
    m = QLINE.match(line.strip())
    if not m:
        return None
    dom = m.group(3).lower().rstrip(".")
    if not dom or "." not in dom:
        return None
    return int(m.group(1)), m.group(2).lower(), dom


def load_watch():
    try:
        w = json.load(open(WATCH_FILE))
    except (OSError, ValueError):
        w = {}
    for k, v in (("devices", {}), ("sent", {}), ("alerts", [])):
        w.setdefault(k, v)
    return w


def save_watch(w):
    os.makedirs(STATE, exist_ok=True)
    tmp = WATCH_FILE + ".tmp"
    json.dump(w, open(tmp, "w"), ensure_ascii=False, indent=1)
    os.replace(tmp, WATCH_FILE)


def watched_macs(w=None, hs=None):
    """MAC → метка для устройств из списка: по MAC или по имени в сети — частный адрес Wi-Fi сменится, имя останется."""
    w = w or load_watch()
    hs = hosts() if hs is None else hs
    out = {}
    for lbl, keys in w["devices"].items():
        ks = {k.lower() for k in keys if k}
        for h in hs:
            if h["mac"] in ks or (h["name"] or "").lower() in ks or (h["hostname"] or "").lower() in ks:
                out.setdefault(h["mac"], lbl)
    return out


def on_query(ts, mac, dom):
    """Один запрос адреса от устройства из списка: в журнал и, если это YouTube, — событие для бота."""
    lbl = sniff["macs"].get(mac)
    if not lbl:
        return
    last = sniff["seen"].get((mac, dom))
    if last and ts - last < DEDUP:
        return
    sniff["seen"][(mac, dom)] = ts
    if len(sniff["seen"]) > 5000:
        sniff["seen"] = {k: v for k, v in sniff["seen"].items() if ts - v < DEDUP}
    os.makedirs(DNS_DIR, exist_ok=True)
    with open(os.path.join(DNS_DIR, time.strftime("%Y-%m-%d", time.gmtime(ts)) + ".tsv"), "a", encoding="utf-8") as f:
        f.write(f"{ts}\t{mac}\t{lbl}\t{dom}\n")
    what = what_of(dom)
    if not what:
        return
    with wlock:
        w = load_watch()
        key = f"{lbl}|{what}"
        if ts - float(w["sent"].get(key) or 0) < ALERT_GAP:
            return
        w["sent"][key] = ts
        w["alerts"] = (w["alerts"] + [{"ts": ts, "mac": mac, "name": lbl, "what": what, "icon": WATCH_ICON.get(what, "👀"),
                                       "domain": dom}])[-ALERT_KEEP:]
        save_watch(w)
    log("слежка:", lbl, what, dom)


def sniff_read(proc):
    for line in proc.stdout:
        try:
            q = parse_query(line)
            if q:
                on_query(*q)
        except Exception as e:
            log("слежка: строка", repr(e))


def sniff_stop():
    p = sniff["proc"]
    if p and p.poll() is None:
        p.terminate()
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
    sniff["proc"] = None


def prune_dns(now=None):
    now = now or time.time()
    keep = {time.strftime("%Y-%m-%d", time.gmtime(now - d * 86400)) for d in range(DNS_KEEP_DAYS + 1)}
    try:
        for f in os.listdir(DNS_DIR):
            if f.endswith(".tsv") and f[:-4] not in keep:
                os.remove(os.path.join(DNS_DIR, f))
    except OSError:
        pass


def watch_tick(force=False):
    """Раз в минуту: кого слушать (MAC по меткам), жива ли запись, старые журналы — удалить."""
    if not force and time.time() - sniff["tick"] < 60:
        return
    sniff["tick"] = time.time()
    w = load_watch()
    if not w["devices"]:
        sniff_stop()
        sniff["macs"], sniff["keys"], sniff["err"] = {}, None, ""
        return
    macs = watched_macs(w)
    sniff["macs"] = macs
    prune_dns()
    alive = bool(sniff["proc"]) and sniff["proc"].poll() is None
    if alive and sniff["keys"] == sorted(macs):
        return
    if sniff["proc"] and not alive:
        sniff["err"] = f"запись остановилась (tcpdump вышел с кодом {sniff['proc'].returncode}), перезапускаю"
    sniff_stop()
    sniff["keys"] = sorted(macs)
    if not macs:
        sniff["err"] = "устройств из списка сейчас нет среди известных роутеру"
        return
    exe = tcpdump_path()
    if not exe:
        sniff["err"] = "на роутере нет программы tcpdump (поставить: opkg install tcpdump)"
        return
    if not alive and time.time() - sniff["started"] < 60 and not force:
        return   # только что падала — не перезапускать каждую секунду
    filt = "udp dst port 53 and (" + " or ".join(f"ether src {m}" for m in sorted(macs)) + ")"
    sniff["proc"] = subprocess.Popen([exe, "-l", "-n", "-tt", "-e", "-p", "-s", "512", "-i", IFACE, filt],
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, errors="replace")
    sniff["started"], sniff["err"] = time.time(), ""
    threading.Thread(target=sniff_read, args=(sniff["proc"],), daemon=True).start()
    log("слежка: слушаю", ", ".join(f"{l} {m}" for m, l in macs.items()))


def watch_note():
    if sniff["err"]:
        return f"\n⚠️ Сейчас не записывается: {sniff['err']}."
    return ""


def act_watch(args):
    """watch on|off <устройство> · watch [list]"""
    sub = (args[0].lower() if args else "list")
    if sub in ("on", "вкл", "add"):
        need(args, 2, "watch on <устройство>")
        hs = resolve(" ".join(args[1:]))
        h = hs[0]
        lbl = h["name"] or h["hostname"] or h["mac"]
        with wlock:
            w = load_watch()
            keys = set(w["devices"].get(lbl, []))
            for x in hs:
                keys |= {x["mac"], (x["hostname"] or "").lower(), (x["name"] or "").lower()}
            w["devices"][lbl] = sorted(k for k in keys if k)
            save_watch(w)
        watch_tick(force=True)
        return (f"👀 Слежу, какие сайты открывает {names(hs)}: открыли YouTube — придёт сообщение (не чаще раза в 30 минут); "
                f"«что открывал за N минут» — history. Узнаю его по MAC и по имени в сети «{h['hostname'] or lbl}». "
                "VPN, «Частную передачу» iCloud и DNS через HTTPS в браузере роутер не видит." + watch_note())
    if sub in ("off", "выкл", "del"):
        need(args, 2, "watch off <устройство>")
        q = " ".join(args[1:]).strip().lower()
        with wlock:
            w = load_watch()
            hit = [l for l, ks in w["devices"].items() if q == l.lower() or q in ks]
            if not hit:
                macs = {x["mac"] for x in resolve(q)}
                hit = [l for l, ks in w["devices"].items() if macs & set(ks)]
            if not hit:
                raise LookupError(f"«{args[1]}» нет в списке слежения.")
            for l in hit:
                w["devices"].pop(l)
                w["sent"] = {k: v for k, v in w["sent"].items() if not k.startswith(l + "|")}
            save_watch(w)
        watch_tick(force=True)
        return f"✅ Больше не слежу: {', '.join(hit)}. Уже записанное удалится само через {DNS_KEEP_DAYS} дней."
    if sub == "list":
        w = load_watch()
        if not w["devices"]:
            return "👀 Слежки за сайтами нет ни у одного устройства. Включить: watch on <устройство>."
        watch_tick(force=True)
        now = {}
        for m, l in sniff["macs"].items():
            now.setdefault(l, []).append(m)
        lines = ["👀 Слежу за сайтами (YouTube — сообщением, остальное — history):"]
        for l in w["devices"]:
            lines.append(f"• {l} — " + (f"сейчас {', '.join(now[l])}" if l in now else "среди известных роутеру сейчас нет"))
        return "\n".join(lines) + watch_note()
    raise ValueError("Есть: watch on <устройство>, watch off <устройство>, watch list")


def act_events(args):
    """Для бота (раз в минуту): события «открыли YouTube», каждое отдаётся один раз. Ответ — JSON."""
    watch_tick()
    with wlock:
        w = load_watch()
        out, w["alerts"] = w["alerts"], []
        if out:
            save_watch(w)
    return json.dumps(out, ensure_ascii=False)


def read_dns(since):
    out = []
    day, end = since - since % 86400, time.time()
    while day <= end:
        try:
            for line in open(os.path.join(DNS_DIR, time.strftime("%Y-%m-%d", time.gmtime(day)) + ".tsv"), encoding="utf-8"):
                c = line.rstrip("\n").split("\t")
                if len(c) == 4 and c[0].isdigit() and int(c[0]) >= since:
                    out.append((int(c[0]), c[1], c[2], c[3]))
        except OSError:
            pass
        day += 86400
    return sorted(out)


def act_history(args):
    """history <устройство> [минут] — какие сайты открывало устройство (по минутам)."""
    need(args, 1, "history <устройство> [минут]")
    mins = 20
    if len(args) > 1 and args[-1].isdigit():
        mins, args = int(args[-1]), args[:-1]
    mins = max(1, min(mins, DNS_KEEP_DAYS * 24 * 60))
    q = " ".join(args).strip()
    w = load_watch()
    lbls = [l for l, ks in w["devices"].items() if q.lower() == l.lower() or q.lower() in ks]
    macs = set()
    if not lbls:
        hs = resolve(q)
        macs = {h["mac"] for h in hs}
        lbls = [l for l, ks in w["devices"].items() if macs & set(ks)]
        if not lbls:
            raise LookupError(f"За «{names(hs)}» не слежу — истории нет. Включить: watch on {q}.")
    recs = [r for r in read_dns(time.time() - mins * 60) if r[2] in lbls or r[1] in macs]
    by_min = []
    for ts, _, _, dom in recs:
        if any(dom == n or dom.endswith("." + n) for n in NOISE):
            continue
        hm, b = local_hm(ts), base_domain(dom)
        b = (WATCH_ICON.get(what_of(dom), "") + " " + b).strip() if what_of(dom) else b
        if by_min and by_min[-1][0] == hm:
            if b not in by_min[-1][1]:
                by_min[-1][1].append(b)
        else:
            by_min.append((hm, [b]))
    who = ", ".join(lbls)
    if not by_min:
        return (f"🕘 {who}: за {mins} мин сайтов не открывал (или роутер их не видел: VPN, «Частная передача» iCloud, "
                "DNS через HTTPS)." + watch_note())
    more = ""
    if len(by_min) > 60:
        more, by_min = f"\n…показаны последние 60 минут с запросами из {len(by_min)}.", by_min[-60:]
    lines = [f"{hm} {', '.join(ds[:12])}" + (f" и ещё {len(ds) - 12}" if len(ds) > 12 else "") for hm, ds in by_min]
    return f"🕘 {who} — какие сайты открывал за {mins} мин (📺 — YouTube):\n" + "\n".join(lines) + more + watch_note()


ACTIONS = {"uroki": act_uroki, "devices": act_devices, "status": act_status, "block": act_block, "unblock": act_unblock,
           "limit": act_limit, "unlimit": act_unlimit, "watch": act_watch, "events": act_events, "history": act_history}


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
            watch_tick()
        except Exception as e:
            log("слежка:", repr(e))
        try:
            r = urllib.request.urlopen(urllib.request.Request(RELAY + "/poll", headers=hdr), timeout=40)
            pause = 0
            if r.status == 204:
                continue
            cmd = json.loads(r.read())
            if time.time() - float(cmd.get("ts") or time.time()) > 50:
                continue   # бот уже не ждёт — не выполнять с опозданием
            global CMD_DEVICES, TZ_OFF
            CMD_DEVICES = cmd.get("devices") or CMD_DEVICES
            if isinstance(cmd.get("tz"), (int, float)):
                TZ_OFF = int(cmd["tz"])
            ok, text = run(cmd.get("action"), [str(x) for x in cmd.get("args") or []])
            if not (cmd.get("action") == "events" and ok and text == "[]"):   # опрос бота раз в минуту — в журнал не писать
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
