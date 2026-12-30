#!/usr/bin/env python3
"""Сторож домашнего роутера на Mac дома (Mac mini, круглосуточно): следит, чинит, подменяет, ведёт учёт.

Раз в минуту:
  1. Проверяет роутер: отвечает ли его API, подключена ли флешка с Entware (накопитель OPKG), жив ли агент бота
     на флешке (S99router-agent status по SSH).
  2. Чинит сам:
     - агент на флешке умер, флешка на месте — перезапускает агента (не чаще раза в 5 минут);
     - флешка отключилась или Entware не отвечает — запускает запасного агента здесь (router_agent.py: «кто в сети»,
       закрыть / открыть интернет, скорость работают; режима уроков нет — он живёт на флешке);
     - беда держится REBOOT_AFTER секунд (по умолчанию 10 минут) — перезагружает роутер, если это разрешено
       (WATCH_REBOOT=1) и с прошлой перезагрузки прошло больше REBOOT_GAP (6 часов). После перезагрузки флешка не
       вернулась — больше не перезагружает, просит владельца переткнуть её руками.
     Всё вернулось — запасного агента останавливает.
  3. Пишет владельцу в Telegram (через сервер, как ответы Mac-помощника), что случилось и что сделано, — один раз
     на событие, без повторов каждую минуту.
  4. Учёт устройств (ROUTER_ACTIVITY): раз в минуту счётчики байт с роутера; строки в ACTIVITY_RAW/<дата>.csv,
     сводка за день — ACTIVITY_OUT/<дата>.md: когда в сети, сколько «в деле» (трафик выше порога), интервалы.

Настройки — переменные окружения (задаёт ~/bin/router_watch_run.sh), плюс всё, что читает router_agent.py:
  ROUTER_RELAY     https://<домен>/api/router — для запасного агента
  MAC_RELAY        https://<домен>/api/mac    — для сообщений владельцу
  ROUTER_SECRETS   файл доступов (пароль роутера и ключ агента)
  ROUTER_DEVICES   таблица устройств (для запасного агента)
  ROUTER_SSH / ROUTER_SSH_KEY  вход на флешку (по умолчанию root@192.168.1.1, ~/.ssh/id_ed25519)
  WATCH_REBOOT     1 — разрешено перезагружать роутер самому (решение владельца), 0 — только сообщать
  REBOOT_AFTER     сколько секунд беды до перезагрузки, по умолчанию 600
  REBOOT_GAP       не чаще одной перезагрузки за столько секунд, по умолчанию 21600
  ROUTER_ACTIVITY  «Имя=метка,метка;Имя=…», метка — MAC или имя в сети (hostname), например
                   «Приставка=aa:bb:…;Ноутбук=aa:bb:…,MacBookAir;Телевизор=aa:bb:…,aa:bb:…»
  ACTIVITY_RAW     папка сырых замеров, по умолчанию ~/Claude_кэш/router/activity
  ACTIVITY_OUT     папка дневных сводок (в базе — её читает бот); пусто — не писать
  ACTIVE_TX_KB     «в деле», если за минуту отдано больше стольких КБ (по умолчанию 150: онлайн-игра шлёт поток вверх)
  ACTIVE_RX_MB     или получено больше стольких МБ (по умолчанию 5: видео)
Проверка: router_watch.py --once (один круг с выводом), --status (состояние без действий)
"""
import csv, datetime, json, os, signal, subprocess, sys, time, urllib.request

# Системный прокси не использовать (С-309, 2026-12-24): VPN на Mac (Shadowrocket) ставит его, пока включён, а urllib
# запоминает — VPN выключили, и сообщения владельцу уходили бы в пустоту. Запасной агент наследует эту настройку.
os.environ["no_proxy"] = "*"

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import router  # noqa: E402
import router_agent as ra  # noqa: E402

MAC_RELAY = os.environ.get("MAC_RELAY", "").rstrip("/")
STATE_DIR = os.path.expanduser(os.environ.get("WATCH_STATE", "~/Library/Application Support/router-watch"))
STATE_FILE = os.path.join(STATE_DIR, "state.json")
ALLOW_REBOOT = os.environ.get("WATCH_REBOOT", "0") == "1"
REBOOT_AFTER = int(os.environ.get("REBOOT_AFTER", "600"))
REBOOT_GAP = int(os.environ.get("REBOOT_GAP", str(6 * 3600)))
RESTART_GAP = 300
FALLBACK_LOG = os.path.expanduser("~/Library/Logs/router-fallback.log")
RAW = os.path.expanduser(os.environ.get("ACTIVITY_RAW", "~/Claude_кэш/router/activity"))
OUT = os.path.expanduser(os.environ.get("ACTIVITY_OUT", ""))
TX_KB = float(os.environ.get("ACTIVE_TX_KB", "150"))
RX_MB = float(os.environ.get("ACTIVE_RX_MB", "5"))
fallback = None   # процесс запасного агента


def log(*a):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), *a, flush=True)


def load():
    try:
        return json.load(open(STATE_FILE))
    except (OSError, ValueError):
        return {}


def save(st):
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = STATE_FILE + ".tmp"
    json.dump(st, open(tmp, "w"), ensure_ascii=False, indent=1)
    os.replace(tmp, STATE_FILE)


def notify(text):
    """Сообщение владельцу в Telegram через сервер (как ответ Mac-помощника без задачи)."""
    log("сообщение:", text.splitlines()[0])
    if not MAC_RELAY:
        return
    try:
        key = ra.relay_key()
        body = json.dumps({"id": f"router-watch-{int(time.time())}", "ok": True,
                           "text": "🛜 Роутер · сторож на Mac mini\n\n" + text}, ensure_ascii=False).encode()
        urllib.request.urlopen(urllib.request.Request(MAC_RELAY + "/result", data=body, headers={
            "X-Router-Key": key, "User-Agent": "router-watch/1", "Content-Type": "application/json"}), timeout=20)
    except Exception as e:
        log("не отправилось:", repr(e))


# ---------- проверка ----------
def check():
    s = {"api": False, "flash": False, "ssh": False, "agent": False}
    try:
        media = ra.R.get("show/media")
        s["api"] = True
        s["flash"] = any(v.get("bus") == "usb" and any(p.get("state") == "MOUNTED" for p in (v.get("partition") or {}).values())
                         for v in media.values() if isinstance(v, dict))
    except Exception as e:
        s["err"] = repr(e)[:200]
        ra.R.op = None
        return s
    try:
        r = router.ssh("/opt/etc/init.d/S99router-agent status", timeout=20)
        s["ssh"] = r.returncode in (0, 1) and ("alive" in r.stdout or "dead" in r.stdout)
        s["agent"] = "alive" in r.stdout
    except Exception as e:
        s["err"] = repr(e)[:200]
    return s


# ---------- запасной агент ----------
def fallback_start():
    global fallback
    if fallback and fallback.poll() is None:
        return False
    env = {**os.environ, "ROUTER_WHO": "Mac mini", "UROKI": "/nonexistent/uroki",
           "ROUTER_STATE": os.path.join(STATE_DIR, "fallback")}
    fallback = subprocess.Popen([sys.executable, os.path.join(HERE, "router_agent.py")], env=env,
                                stdout=open(FALLBACK_LOG, "a"), stderr=subprocess.STDOUT, start_new_session=True)
    log("запасной агент запущен, pid", fallback.pid)
    return True


def fallback_stop():
    global fallback
    if fallback and fallback.poll() is None:
        fallback.terminate()
        try:
            fallback.wait(10)
        except subprocess.TimeoutExpired:
            fallback.kill()
        log("запасной агент остановлен")
    fallback = None


# ---------- решение ----------
def hm(t):
    return time.strftime("%H:%M", time.localtime(t))


def tick(st, act=True):
    now = time.time()
    s = check()
    ok = s["api"] and s["flash"] and s["agent"]
    if ok:
        if fallback:
            fallback_stop()
        if st.get("since") and st.get("told"):   # сообщаем о починке, только если раньше писали о беде
            done = st.get("done") or []
            notify(f"✅ Всё снова работает: флешка на месте, агент на роутере на связи, режим уроков доступен.\n\n"
                   f"Сбой был с {hm(st['since'])} до {hm(now)}." + ("\nЧто сделал: " + "; ".join(done) + "." if done else ""))
        for k in ("since", "kind", "told", "done", "rebooted_in_episode", "asked_hands", "restart_at"):
            st.pop(k, None)
        return s
    if not s["api"]:
        kind = "router"
    elif s["flash"] and s["ssh"]:
        kind = "agent"
    else:
        kind = "flash"
    if not st.get("since"):
        st["since"] = now
    st["kind"] = kind
    done = st.setdefault("done", [])
    age = now - st["since"]
    if not act:
        return s

    if kind == "router":
        # роутер не отвечает даже здесь — перезагружается, завис или пропало питание; сделать отсюда нечего
        fallback_stop()
        if age >= 300 and st.get("told") != "router":
            notify(f"⚠️ Роутер не отвечает Mac mini с {hm(st['since'])}. Если дома нет интернета — проверь питание роутера "
                   "и розетку провайдера. Сообщение может прийти с опозданием: у Mac mini интернет через этот же роутер.")
            st["told"] = "router"
        return s

    if age < 90:
        return s   # одна неудачная проверка — ещё не беда (SSH мог не ответить разово)

    if kind == "agent":
        if age >= 300 and st.get("told") is None:
            notify("⚠️ Агент на роутере не отвечает, хотя флешка на месте. Перезапускаю его; режим уроков может не "
                   "включаться, пока он не поднимется.")
            st["told"] = "agent"
        if now - st.get("restart_at", 0) >= RESTART_GAP:
            r = router.ssh("/opt/etc/init.d/S99router-agent restart", timeout=30)
            st["restart_at"] = now
            done.append(f"{hm(now)} перезапустил агента на флешке")
            log("перезапуск агента:", r.stdout.strip(), r.stderr.strip())
    else:  # флешка
        if fallback_start():
            done.append(f"{hm(now)} включил запасного агента на Mac mini")
        if st.get("told") not in ("flash", "reboot", "hands"):
            notify("⚠️ Флешка в роутере отключилась — агент на роутере и режим уроков не работают.\n\n"
                   "«Кто в сети», закрыть / открыть интернет и скорость пока выполняет Mac mini."
                   + (f" Не вернётся за {REBOOT_AFTER // 60} мин — перезагружу роутер сам (интернет пропадёт на 2–3 мин)."
                      if ALLOW_REBOOT else " Переткни флешку в USB роутера."))
            st["told"] = "flash"

    if age >= REBOOT_AFTER:
        if st.get("rebooted_in_episode"):
            if age >= st["rebooted_in_episode"] + REBOOT_AFTER and not st.get("asked_hands"):
                notify("❌ Перезагрузка не помогла: флешка в роутере так и не видна. Вынь её из USB и вставь обратно "
                       "(интернет не пропадёт). Если не поможет — флешку пора менять. Запасной агент на Mac mini работает.")
                st["asked_hands"] = True
                st["told"] = "hands"
        elif ALLOW_REBOOT and now - st.get("last_reboot", 0) >= REBOOT_GAP:
            notify(f"🔄 Сбой держится {int(age // 60)} мин — перезагружаю роутер. Интернет дома пропадёт на 2–3 минуты.")
            try:
                router.backup()
                router.reboot()
            except Exception as e:      # роутер обычно рвёт соединение, уходя в перезагрузку
                log("перезагрузка:", repr(e))
            st["last_reboot"] = now
            st["rebooted_in_episode"] = age
            st["told"] = "reboot"
            done.append(f"{hm(now)} перезагрузил роутер")
            fallback_stop()
        elif not ALLOW_REBOOT and st.get("told") != "hands":
            notify("❌ Роутер сам не починился за 10 минут. Переткни флешку или перезагрузи роутер.")
            st["told"] = "hands"
    return s


# ---------- учёт устройств ----------
def parse_activity():
    out = []
    for part in os.environ.get("ROUTER_ACTIVITY", "").split(";"):
        if "=" in part:
            name, tags = part.split("=", 1)
            out.append((name.strip(), [t.strip().lower() for t in tags.split(",") if t.strip()]))
    return out


def activity(st):
    groups = parse_activity()
    if not groups:
        return
    try:
        hosts = ra.R.get("show/ip/hotspot").get("host", [])
    except Exception as e:
        log("учёт: роутер не ответил", repr(e))
        return
    now = datetime.datetime.now()
    prev = st.setdefault("counters", {})
    rows = []
    for name, tags in groups:
        hs = [h for h in hosts if (h.get("mac") or "").lower() in tags or (h.get("hostname") or "").lower() in tags]
        online = any(h.get("active") for h in hs)
        tx = rx = 0
        for h in hs:
            mac, ht, hr = h.get("mac"), int(h.get("txbytes") or 0), int(h.get("rxbytes") or 0)
            p = prev.get(mac)
            # счётчики сбрасываются при переподключении — тогда за минуту считаем то, что накопилось с нуля
            if p and ht >= p[0] and hr >= p[1]:
                tx += ht - p[0]; rx += hr - p[1]
            elif p:
                tx += ht; rx += hr
            prev[mac] = [ht, hr]
        # tx/rx — со стороны роутера (как у Wi-Fi): txbytes — отдал устройству, rxbytes — получил от него (не проверено замером)
        up_kb, down_mb = rx / 1024, tx / 1048576
        busy = online and (up_kb >= TX_KB or down_mb >= RX_MB)
        rows.append([now.strftime("%Y-%m-%d %H:%M"), name, int(online), int(busy), round(up_kb), round(down_mb, 1)])
    os.makedirs(RAW, exist_ok=True)
    day = now.strftime("%Y-%m-%d")
    path = os.path.join(RAW, day + ".csv")
    new = not os.path.exists(path)
    with open(path, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["время", "устройство", "в сети", "в деле", "отдало КБ", "скачало МБ"])
        w.writerows(rows)
    if OUT and (now.minute % 5 == 0 or new):
        summary(day, path)


def spans(minutes, gap=5):
    """Минуты (datetime) → интервалы; разрывы до gap минут склеиваются."""
    out = []
    for m in minutes:
        if out and (m - out[-1][1]).total_seconds() <= gap * 60:
            out[-1][1] = m
        else:
            out.append([m, m])
    return out


def summary(day, path):
    data = {}
    for r in csv.DictReader(open(path)):
        t = datetime.datetime.strptime(r["время"], "%Y-%m-%d %H:%M")
        d = data.setdefault(r["устройство"], {"on": [], "busy": [], "up": 0.0, "down": 0.0})
        if r["в сети"] == "1":
            d["on"].append(t)
        if r["в деле"] == "1":
            d["busy"].append(t)
        d["up"] += float(r["отдало КБ"]) / 1024
        d["down"] += float(r["скачало МБ"])
    hhmm = lambda n: f"{n // 60} ч {n % 60:02d} мин" if n >= 60 else f"{n} мин"
    lines = [f"# Активность устройств — {day}", "",
             f"Собирает сторож роутера на Mac mini раз в минуту; обновлено {time.strftime('%H:%M')}. "
             f"«В деле» — минута, когда устройство отдало больше {TX_KB:g} КБ (игра, звонок) или скачало больше "
             f"{RX_MB:g} МБ (видео); порог предварительный, подбирается. «В сети» ≠ «играет»: приставка может стоять "
             "в режиме покоя. Сырые замеры — на Mac mini в `~/Claude_кэш/router/activity/`.", ""]
    for name, d in data.items():
        lines.append(f"## {name}")
        if not d["on"]:
            lines += ["- сегодня в сети не было", ""]
            continue
        lines.append(f"- в сети: {hhmm(len(d['on']))}, впервые в {d['on'][0]:%H:%M}, последний раз в {d['on'][-1]:%H:%M}; "
                     "интервалы: " + ", ".join(f"{a:%H:%M}–{b:%H:%M}" for a, b in spans(d["on"])))
        if d["up"] == 0 and d["down"] == 0:
            # роутер считает байты только у тех, кто подключён к его Wi-Fi напрямую (проверено 2026-12-22:
            # у Mac на кабеле и за другой точкой доступа счётчики нулевые)
            lines.append("- трафик роутер не видит (кабель или другая точка Wi-Fi) — «в деле» не посчитать, только время в сети")
        else:
            busy = spans(d["busy"])
            lines.append(f"- в деле: {hhmm(len(d['busy']))}" + (": " + ", ".join(
                f"{a:%H:%M}–{b:%H:%M}" for a, b in busy) if busy else ""))
            lines.append(f"- трафик: отдало {d['up']:.0f} МБ, скачало {d['down']:.0f} МБ")
        lines.append("")
    os.makedirs(OUT, exist_ok=True)
    tmp = os.path.join(OUT, f".{day}.md.tmp")
    open(tmp, "w", encoding="utf-8").write("\n".join(lines))
    os.replace(tmp, os.path.join(OUT, f"{day}.md"))


def main():
    if "--status" in sys.argv:
        print(json.dumps(check(), ensure_ascii=False))
        return
    once = "--once" in sys.argv
    signal.signal(signal.SIGTERM, lambda *_: (fallback_stop(), sys.exit(0)))
    log("старт; перезагрузка роутера", "разрешена" if ALLOW_REBOOT else "запрещена")
    while True:
        st = load()
        try:
            s = tick(st)
            if once or s != st.get("last_check"):
                log("состояние:", json.dumps(s, ensure_ascii=False))
            st["last_check"] = s
        except Exception as e:
            log("ошибка проверки:", repr(e))
        try:
            activity(st)
        except Exception as e:
            log("ошибка учёта:", repr(e))
        save(st)
        if once:
            fallback_stop()
            return
        time.sleep(60 - time.time() % 60 + 1)


if __name__ == "__main__":
    main()
