#!/usr/bin/env python3
"""Отопление на даче: отчёт и режимы реле Sonoff через облако eWeLink. Без ИИ, лимиты Claude не тратит.

  dacha.py report            — отчёт по своему дому: температура по комнатам, что греет, бойлер, связь
  dacha.py report все        — отчёт по всем домам аккаунта (только чтение)
  dacha.py mode зимний       — все реле: включать ниже 5, выключать выше 7 °C; бойлер выключить
  dacha.py mode комфорт      — 23 / 24 °C, у комнат из EWL_HOME_COMFORT — свои границы; бойлер включить
  dacha.py mode прогрев      — 26 / 27 °C; бойлер включить
  dacha.py mode <режим> мама — то же во втором доме; зимний там: греть только комнаты с водой, остальные реле выключить; бойлер не трогает
  dacha.py mode <режим> [мама] проба — показать, что изменится, ничего не меняя
  dacha.py room <комната> on|off|<градусы> [мама] [проба] — один обогреватель: on — границы «Комфорта», off — границы «Зимнего»
                               (комнаты без воды во втором доме — совсем выключить), градусы 5–27 — держать столько (включать на 1 ниже)
  dacha.py dogon             — отправить последний режим тем, кто его не получил (таймер dacha-dogon, раз в 5 минут)

Кто не получил приказ (не в сети, не подтвердил), записан в .pending рядом с настройками; новый режим эту запись заменяет.
Нет записи — догон в облако не ходит. «Комфорт» и «Прогрев» догоняют 3 дня, «Зимний» — без срока: он защищает от мороза.
Получившее приказ реле догон больше не трогает: выключили «Авто» руками — так и останется, это покажет отчёт.

Меняет только реле отопления (THR316D/THR320D — тип 181, TH10/TH16 — тип 15) и розетку EWL_BOILER. Другие розетки (интернет, свет) не трогает.
Второй дом — чужой аккаунт с общим доступом: менять по прямому решению владельца бота (2026-12-26), хозяев предупредить.
Границы хранит само реле: защита от мороза работает и без интернета. После записи всё перечитывается и сверяется.
Настройки — /root/.config/ewelink.env (600): EWL_LOGIN, EWL_PASS, EWL_COUNTRY=+7, EWL_HOME, EWL_BOILER;
EWL_HOME_COMFORT="Детская=24-26,Туалет (2 этаж)=25-26" — комнаты своего дома с другими границами в «Комфорте»
(имя — как у реле, скобки и пробелы можно, регистр не важен; между комнатами запятая);
EWL_HOME2, EWL_HOME2_WINTER="Кухня=3-6,Ванная=4-6" — комнаты с водой второго дома. Ключ входа — рядом, .token.
Облако пускает один вход на приложение: вход с другого компьютера гасит ключ — тогда скрипт входит заново сам."""
import base64, copy, fcntl, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ewelink_sign import APPID, REGIONS, sign

CONF = os.environ.get("EWL_CONF") or "/root/.config/ewelink.env"
MODES = {"зимний": (5.0, 7.0, "off"), "комфорт": (23.0, 24.0, "on"), "прогрев": (26.0, 27.0, "on")}
WAIT = 3 * 86400   # сколько догонять «Комфорт» и «Прогрев»: дальше приказ мог устареть
PAUSE = 0.6   # облако просит не чаще раза в 0,5 с


class Err(Exception):
    pass


class Relogin(Exception):
    pass


def conf():
    out = {"EWL_COUNTRY": "+7", "EWL_BOILER": "Бойлер"}
    try:
        with open(CONF, encoding="utf-8") as f:
            for line in f:
                k, eq, v = line.strip().partition("=")
                if eq and not k.startswith("#"):
                    out[k.strip()] = v.strip().strip('"')
    except OSError:
        raise Err("Нет настроек входа в eWeLink на сервере.")
    miss = [k for k in ("EWL_LOGIN", "EWL_PASS", "EWL_HOME") if not out.get(k)]
    if miss:
        raise Err("В настройках eWeLink не хватает: " + ", ".join(miss))
    return out


def http(url, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **(headers or {})})
    try:
        return json.loads(urllib.request.urlopen(req, timeout=15).read())
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise Relogin()
        raise Err("Облако eWeLink: превышен лимит запросов." if e.code == 403 else f"Облако eWeLink ответило {e.code}.")
    except (OSError, ValueError) as e:
        raise Err(f"Облако eWeLink не отвечает ({type(e).__name__}).")


class Cloud:
    def __init__(self):
        self.c = conf()
        self.file = CONF + ".token"
        self.token = ""
        try:
            with open(self.file) as f:
                self.region, self.token = json.load(f)["token"].split(":", 1)
        except (OSError, ValueError, KeyError):
            self.region = REGIONS[self.c["EWL_COUNTRY"]][1]

    def url(self, path):
        return f"https://{self.region}-apia.coolkit.c{'n' if self.region == 'cn' else 'c'}{path}"

    def login(self):
        body = json.dumps({"password": self.c["EWL_PASS"], "countryCode": self.c["EWL_COUNTRY"], "email": self.c["EWL_LOGIN"]}).encode()
        h = {"Authorization": "Sign " + base64.b64encode(sign(body)).decode(), "X-CK-Appid": APPID}
        for _ in range(2):
            r = http(self.url("/v2/user/login"), body, h)
            if r.get("error") != 10004:   # 10004 — аккаунт в другом регионе
                break
            self.region = r["data"]["region"]
        if r.get("error"):
            raise Err("eWeLink не пустил: проверить почту и пароль в доступах.")
        self.token = r["data"]["at"]
        fd = os.open(self.file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"token": f"{self.region}:{self.token}"}, f)

    def call(self, path, data=None):
        for attempt in (0, 1):
            if not self.token:
                self.login()
            try:
                r = http(self.url(path), None if data is None else json.dumps(data).encode(), {"Authorization": "Bearer " + self.token})
                if r.get("error") in (401, 406):
                    raise Relogin()
                return r
            except Relogin:
                self.token = ""
        raise Err("eWeLink снова просит войти: кто-то одновременно входит в тот же аккаунт. Повтори через минуту.")

    def homes(self):
        """{название дома: [устройства]}"""
        r = self.call("/v2/family")
        if r.get("error"):
            raise Err(f"eWeLink не отдал список домов (код {r['error']}).")
        out = {}
        for h in r["data"]["familyList"]:
            t = self.call("/v2/device/thing?" + urllib.parse.urlencode({"num": 0, "familyid": h["id"]}))
            if t.get("error"):
                raise Err(f"eWeLink не отдал устройства дома (код {t['error']}).")
            out[h["name"]] = [i["itemData"] for i in t["data"]["thingList"] if "deviceid" in i["itemData"]]
        return out

    def set(self, did, params):
        time.sleep(PAUSE)
        return self.call("/v2/device/thing/status", {"type": 1, "id": did, "params": params}).get("error")


def kind(d):
    return (d.get("extra") or {}).get("uiid")


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def limits(d):
    """(включать ниже, выключать выше, включено ли «Авто») или None — программы на обогрев нет либо она не одна."""
    p = d.get("params") or {}
    if kind(d) == 181:
        ac, on, lo, hi = p.get("autoControl") or [], p.get("autoControlEnabled") == 1, "low", "high"
        if len(ac) != 1 or ac[0].get("deviceType") != "temperature":
            return None
        t = ac[0].get("targets") or []
    else:
        t, lo, hi = p.get("targets") or [], "targetLow", "targetHigh"
        on = p.get("mainSwitch") == "on" and p.get("deviceType") == "temperature"
    a = {k: (num(x[k]), (x.get("reaction") or {}).get("switch")) for x in t for k in (lo, hi) if k in x}
    if len(a) != 2 or a[lo][1] != "on" or a[hi][1] != "off" or None in (a[lo][0], a[hi][0]):
        return None
    return a[lo][0], a[hi][0], on


def heaters(devs):
    return sorted((d for d in devs if kind(d) in (15, 181)), key=lambda d: d.get("name") or "")


def boiler(devs, name):
    return next((d for d in devs if kind(d) == 190 and (d.get("name") or "").lower() == name.lower()), None)


def outlet(d):
    s = (d.get("params") or {}).get("switches") or [{}]
    return s[0].get("switch")


def g(x):
    return f"{x:g}".replace(".", ",")


def rooms(cl, key):
    """Комнаты со своими границами из настроек: «Кухня=3-6,Ванная=4-6» → {название строчными: (ниже, выше)}."""
    out = {}
    for part in filter(None, (x.strip() for x in cl.c.get(key, "").split(","))):
        room, _, rng = part.partition("=")
        a, _, b = rng.partition("-")
        if num(a) is None or num(b) is None or not 2 <= num(a) < num(b) <= 27:
            raise Err(f"В настройках eWeLink неверные границы комнат ({key}).")
        out[room.strip().lower()] = (num(a), num(b))
    return out


def mode_of(hs, comfort):
    """Режим по реле, которые в сети: молчащее реле не должно прятать режим остальных."""
    hs = [d for d in hs if d.get("online")]
    for name, m in MODES.items():
        own = comfort if name == "комфорт" else {}
        if hs and all(limits(d) == (*own.get((d.get("name") or "").lower(), m[:2]), True) for d in hs):
            return name.capitalize()
    return ""


def pending():
    """Приказы, которые дошли не до всех: {дом: {mode, second, ts, ids: {id: [название, причина]}}}."""
    try:
        with open(CONF + ".pending", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise Err("Не читается список реле, которые ждут приказ (.pending).")


def remember(home, name, second, ids, ts=None):
    p = pending()
    p.pop(home, None)
    if ids:
        p[home] = {"mode": name, "second": second, "ts": ts or time.time(), "ids": ids}
    file = CONF + ".pending"
    if not p:
        if os.path.exists(file):
            os.remove(file)
        return
    fd = os.open(file + ".new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(p, f, ensure_ascii=False)
    os.replace(file + ".new", file)


def alive(w):
    return w["mode"] == "зимний" or time.time() - w["ts"] < WAIT


def missed(w):
    """Строки «приказ не получили» для ответа и отчёта."""
    return [f"❗️ **Внимание: приказ «{w['mode'].capitalize()}» не получили:**"] + [f"❗️ {n} — {why}" for n, why in w["ids"].values()] + [
        "Отправлю сам, как только ответят."]


def report(home, devs, boiler_name, second=False, comfort=None, told=False):
    """told — о неполучивших приказ уже сказано выше, в ответе на режим."""
    hs, out = heaters(devs), [f"🏠 **{home}**"]
    live = [d for d in devs if d.get("online")]
    if devs and not live:
        return "\n".join(out + ["❌ Ни одно устройство не в сети: в доме нет интернета или света. Реле держат последние границы сами."])
    out.append(f"📶 Связь есть: в сети {len(live)} из {len(devs)} устройств")
    if hs:
        out.append(f"🎛 Режим: {mode_of(hs, comfort or {}) or 'разный или не задан'}")
        out.append(f"🔥 Греют: {sum(1 for d in hs if d.get('online') and d['params'].get('switch') == 'on')} из {len(hs)}")
    b = boiler(devs, boiler_name)
    if b:
        out.append("🚿 Бойлер: " + ("⚠️ не в сети" if not b.get("online") else "включён" if outlet(b) == "on" else "выключен"))
    if hs:
        out.append("")
    w = pending().get(home)
    w = w if w and alive(w) else None
    off = []
    for d in hs:
        p, l, t = d["params"], limits(d), num(d["params"].get("currentTemperature"))
        temp = "— °C" if t is None else f"{g(t)} °C"
        if not d.get("online"):
            out.append(f"⚠️ {d.get('name')} — не в сети, последнее {temp}")
        else:
            out.append(f"{'🔥' if p.get('switch') == 'on' else '⚪️'} {d.get('name')} — {temp}" + (f" ({g(l[0])}–{g(l[1])})" if l and l[2] else ""))
        if (not l or not l[2]) and not (w and d["deviceid"] in w["ids"]):
            off.append(d.get("name"))
    if w and not told:
        out += ["", *missed(w)]
    if off and second:
        out += ["", "ℹ️ «Авто» выключено: " + ", ".join(off)]
    elif off:
        out += ["", "❗️ «Авто» выключено, сами не включатся, даже если похолодает: " + (", ".join(off) if len(off) < len(hs) else "все реле")]
    return "\n".join(out)


def plan(cl, name, second):
    """Что должно быть на каждом реле: (дом, функция реле → (ниже, выше) или None — выключить, бойлер on/off или None — не трогать)."""
    lo, hi, sw = MODES[name]
    if not second:
        own = rooms(cl, "EWL_HOME_COMFORT") if name == "комфорт" else {}
        return cl.c["EWL_HOME"], lambda d: own.get((d.get("name") or "").lower(), (lo, hi)), sw
    if not cl.c.get("EWL_HOME2"):
        raise Err("Второй дом в настройках eWeLink не задан.")
    if name != "зимний":
        return cl.c["EWL_HOME2"], lambda d: (lo, hi), None
    keep = rooms(cl, "EWL_HOME2_WINTER")   # зимой во втором доме греются только комнаты с водой, остальные реле выключены
    if not keep:
        raise Err("Для второго дома не заданы комнаты, которые греть зимой.")
    return cl.c["EWL_HOME2"], lambda d: keep.get((d.get("name") or "").lower()), None


def matches(d, want):
    l = limits(d)
    if want is None:
        return not (l and l[2]) and (d["params"].get("mainSwitch") != "on") and d["params"].get("switch") != "on"
    return bool(l) and l == (want[0], want[1], True)


def params(d, want):
    """Что записать в реле. У THR316D меняются только границы в его программе, дни и часы — прежние."""
    if kind(d) == 181:
        ac = copy.deepcopy(d["params"]["autoControl"])
        for x in ac[0]["targets"]:
            k, v = ("low", want[0]) if "low" in x else ("high", want[1])
            x[k] = f"{v:.1f}" if isinstance(x[k], str) else v
        return {"autoControl": ac, "autoControlEnabled": 1}
    if want is None:
        return {"mainSwitch": "off", "deviceType": "normal", "switch": "off"}
    return {"mainSwitch": "on", "deviceType": "temperature", "targets": [
        {"targetHigh": f"{want[1]:.1f}", "reaction": {"switch": "off"}}, {"targetLow": f"{want[0]:.1f}", "reaction": {"switch": "on"}}]}


def custom(d):
    return kind(d) == 181 and not limits(d)


def say(want):
    return "выключить" if want is None else f"{g(want[0])}–{g(want[1])}, «Авто» включить"


def set_mode(cl, name, second=False, dry=False):
    home, want, sw = plan(cl, name, second)
    devs = cl.homes().get(home)
    if devs is None:
        raise Err(f"В eWeLink нет дома «{home}».")
    hs = heaters(devs)
    if not hs:
        raise Err(f"В доме «{home}» не нашёл реле отопления.")
    lost = {n.strip().lower() for n in cl.c.get("EWL_HOME2_WINTER", "").split(",") for n in [n.partition("=")[0]] if n.strip()} - {
        (d.get("name") or "").lower() for d in hs} if second and name == "зимний" else set()
    if lost:   # комнату с водой переименовали — иначе выключили бы её обогрев
        raise Err("Не нашёл комнаты с водой: " + ", ".join(sorted(lost)) + ". Ничего не менял.")
    b, bad = boiler(devs, cl.c["EWL_BOILER"]) if sw else None, {}
    if dry:
        out = [f"Проба, ничего не меняю. Дом «{home}», режим «{name.capitalize()}»"]
        for d in hs:
            out.append(f"• {d['name']}: " + ("не в сети" if not d.get("online") else "своя программа, не трону" if custom(d)
                       else "уже так" if matches(d, want(d)) else say(want(d))))
        out.append("• Бойлер: " + ("не трогаю" if not sw else "не нашёл" if not b else "не в сети" if not b.get("online")
                                   else "уже так" if outlet(b) == sw else "включить" if sw == "on" else "выключить"))
        return "\n".join(out), True
    # Записываем до отправки: если всё оборвётся на середине, догон доведёт этот режим, а не прошлый
    remember(home, name, second, {d["deviceid"]: [d["name"], "не подтвердило"] for d in hs + ([b] if b else [])
                                   if (outlet(d) != sw if d is b else not custom(d) and not matches(d, want(d)))})
    for _ in (0, 1):   # вторая попытка — только для тех, у кого не сошлось
        for d in hs:
            if not d.get("online"):
                bad[d["deviceid"]] = "не в сети"
            elif custom(d):
                bad[d["deviceid"]] = "своя программа «Авто», не трогал"
            elif not matches(d, want(d)):
                e = cl.set(d["deviceid"], params(d, want(d)))
                bad[d["deviceid"]] = f"не приняло (код {e})" if e else "не подтвердило"
        if b and b.get("online") and outlet(b) != sw:
            cl.set(b["deviceid"], {"switches": [{"switch": sw, "outlet": 0}]})
        time.sleep(4 * (PAUSE > 0))
        devs = cl.homes()[home]
        hs, b = heaters(devs), boiler(devs, cl.c["EWL_BOILER"]) if sw else None
        for d in hs:
            if matches(d, want(d)):
                bad.pop(d["deviceid"], None)
        if not [v for v in bad.values() if v.startswith("не п")] and (not b or not b.get("online") or outlet(b) == sw):
            break
    done = sum(matches(d, want(d)) for d in hs)
    b_ok = not sw or (bool(b) and bool(b.get("online")) and outlet(b) == sw)
    ids = {d["deviceid"]: [d["name"], bad.get(d["deviceid"], "не подтвердило")] for d in hs if not custom(d) and not matches(d, want(d))}
    if b and not b_ok:
        ids[b["deviceid"]] = [b["name"], "не подтвердил" if b.get("online") else "не в сети"]
    remember(home, name, second, ids)
    out = [f"{'✅' if done == len(hs) and b_ok else '❗️'} **{home}: режим «{name.capitalize()}» — {done} из {len(hs)} реле**"]
    if second and name == "зимний":
        out.append("Греются только комнаты с водой: " + ", ".join(f"{d['name']} {g(want(d)[0])}–{g(want(d)[1])} °C" for d in hs if want(d)) + "; остальные выключены")
    else:
        own = [f"{d['name']} {g(want(d)[0])}–{g(want(d)[1])}" for d in hs if want(d) != MODES[name][:2]]
        out.append(f"Включать ниже {g(MODES[name][0])}, выключать выше {g(MODES[name][1])} °C" + ("; " + ", ".join(own) if own else ""))
    if sw and (b_ok or not b):
        out.append("❗️ Бойлер не переключился: не нашёл розетку" if not b else f"🚿 Бойлер {'включён' if sw == 'on' else 'выключен'}")
    out += [f"❗️ {d['name']} — своя программа «Авто», не трогал" for d in hs if custom(d)]
    if ids:
        out += ["", *missed(pending()[home])]
    return "\n".join(out + ["", report(home, devs, cl.c["EWL_BOILER"], second, {} if second else rooms(cl, "EWL_HOME_COMFORT"), told=True)]), done == len(hs) and b_ok


def find_room(hs, name):
    """Обогреватель по названию комнаты: полное совпадение, иначе по началам слов («кухне» → «Кухня»). Не угадываем."""
    n = " ".join(name.lower().replace("ё", "е").split())
    names = {d["deviceid"]: (d.get("name") or "").lower().replace("ё", "е") for d in hs}
    hit = [d for d in hs if names[d["deviceid"]] == n]
    if not hit:
        stems = [w[:max(4, len(w) - 2)] for w in re.findall(r"[а-яa-z0-9]+", n)]
        hit = [d for d in hs if stems and all(any(w.startswith(x) for w in re.findall(r"[а-яa-z0-9]+", names[d["deviceid"]])) for x in stems)]
    if len(hit) != 1:
        raise Err((f"Под «{name}» подходит несколько обогревателей: " if hit else f"Нет обогревателя «{name}». Есть: ")
                  + ", ".join(d.get("name") or "?" for d in hit or hs) + ". Ничего не менял.")
    return hit[0]


def set_room(cl, name, order, second=False, dry=False):
    """Один обогреватель. «Выключить» не снимает защиту от мороза там, где есть вода: это границы «Зимнего»."""
    t = num(order.replace(",", "."))
    if order not in ("on", "off") and (t is None or not 5 <= t <= 27):
        raise Err("Обогревателю можно сказать on, off или градусы от 5 до 27.")
    home, want_of, _ = plan(cl, "зимний" if order == "off" else "комфорт", second)
    devs = cl.homes().get(home)
    if devs is None:
        raise Err(f"В eWeLink нет дома «{home}».")
    d = find_room(heaters(devs), name)
    want = (t - 1, t) if t is not None else want_of(d)
    what = "выключен" if want is None else f"держит {g(want[0])}–{g(want[1])} °C"
    if not d.get("online"):
        raise Err(f"{home}, {d['name']}: не в сети, приказ не отправлен.")
    if custom(d):
        raise Err(f"{home}, {d['name']}: своя программа «Авто», не трогал.")
    if dry:
        return f"Проба, ничего не меняю. {home}, {d['name']}: будет — {what}."
    w = pending().get(home)
    if w and d["deviceid"] in w["ids"]:   # прежний режим это реле больше не догоняет: новый приказ важнее
        remember(home, w["mode"], w["second"], {i: v for i, v in w["ids"].items() if i != d["deviceid"]}, w["ts"])
    for _ in (0, 1):
        if not matches(d, want):
            cl.set(d["deviceid"], params(d, want))
            time.sleep(4 * (PAUSE > 0))
            d = next(x for x in cl.homes()[home] if x["deviceid"] == d["deviceid"])
    if not matches(d, want):
        raise Err(f"{home}, {d['name']}: реле не подтвердило приказ.")
    now = num(d["params"].get("currentTemperature"))
    return f"✅ {home}, {d['name']}: {what}" + ("" if now is None else f"; сейчас {g(now)} °C") + (
        ". Совсем не выключен: при морозе защищает воду" if order == "off" and want else "") + "."


def dogon(cl):
    """Отправить режим только тем, кто его не получил и появился в сети. Возвращает текст для владельца или ""."""
    out, homes = [], cl.homes()
    for home, w in pending().items():
        _, want, sw = plan(cl, w["mode"], w["second"])
        def left(devs):
            return {d["deviceid"]: d for d in devs if d["deviceid"] in w["ids"]
                    and d.get("name") == w["ids"][d["deviceid"]][0]}   # переименовали — границы по имени уже не те, не трогаем
        def good(d):
            return outlet(d) == sw if kind(d) == 190 else matches(d, want(d))
        todo = [d for d in left(homes.get(home, [])).values() if d.get("online") and (kind(d) == 190 or not custom(d))]
        for d in todo:
            if not good(d):
                cl.set(d["deviceid"], {"switches": [{"switch": sw, "outlet": 0}]} if kind(d) == 190 else params(d, want(d)))
        if not todo:
            continue
        time.sleep(4 * (PAUSE > 0))
        now = left(cl.homes().get(home, []))
        got = [d["deviceid"] for d in todo if d["deviceid"] in now and now[d["deviceid"]].get("online") and good(now[d["deviceid"]])]
        if got:
            names = ", ".join(w["ids"][i][0] for i in got)
            rest = {i: v for i, v in w["ids"].items() if i not in got}
            remember(home, w["mode"], w["second"], rest, w["ts"])
            out.append(f"✅ {home}: снова на связи, режим «{w['mode'].capitalize()}» дошёл — {names}" + (
                "\n❗️ Ещё ждут: " + ", ".join(v[0] for v in rest.values()) if rest else ""))
    return "\n\n".join(out)


def tell(text):
    """Сообщение владельцу в Telegram; без ключа бота — только в журнал сервера."""
    tok, chat = os.environ.get("TG_TOKEN"), os.environ.get("TG_ALLOWED", "").split(",")[0].strip()
    if tok and chat:
        try:
            urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/sendMessage",
                                   urllib.parse.urlencode({"chat_id": chat, "text": text}).encode(), timeout=30)
        except OSError as e:   # в тексте ошибки может быть адрес с ключом
            print("Telegram не принял сообщение:", type(e).__name__)


def main(a):
    a = [x.lower().strip("«»\"") for x in a]
    if a and a[0] == "report" and a[1:] in ([], ["все"]):
        cl = Cloud()
        homes = cl.homes()
        if a[1:] == [] and cl.c["EWL_HOME"] not in homes:
            raise Err(f"В eWeLink нет дома «{cl.c['EWL_HOME']}».")
        names = list(homes) if a[1:] else [cl.c["EWL_HOME"]]
        print("\n\n".join(report(n, homes[n], cl.c["EWL_BOILER"], n != cl.c["EWL_HOME"], rooms(cl, "EWL_HOME_COMFORT") if n == cl.c["EWL_HOME"] else {}) for n in names))
        return 0
    if len(a) >= 2 and a[0] == "mode" and a[1] in MODES and a[2:] in ([], ["проба"], ["мама"], ["мама", "проба"]):
        cl = Cloud()
        with open(CONF + ".lock", "w") as f:   # два режима сразу не выставляем
            fcntl.flock(f, fcntl.LOCK_EX)
            text, ok = set_mode(cl, a[1], "мама" in a[2:], "проба" in a[2:])
        print(text)
        return 0 if ok else 1
    tail = [x for x in a[1:] if x in ("мама", "проба")]
    body = [x for x in a[1:] if x not in ("мама", "проба")]
    if a and a[0] == "room" and len(body) >= 2:
        cl = Cloud()
        with open(CONF + ".lock", "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            print(set_room(cl, " ".join(body[:-1]), body[-1], "мама" in tail, "проба" in tail))
        return 0
    if a == ["dogon"]:
        if not pending():
            return 0
        with open(CONF + ".lock", "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            for home, w in pending().items():
                if not alive(w):
                    remember(home, w["mode"], w["second"], {})
                    text = f"❗️ {home}: режим «{w['mode'].capitalize()}» за 3 дня так и не дошёл — " + ", ".join(v[0] for v in w["ids"].values()) + ". Больше не пробую."
                    print(text)
                    tell(text)
            try:
                text = dogon(Cloud()) if pending() else ""
            except Err as e:   # облако сбоит — попробуем через 5 минут; неполученное видно в отчёте
                print(f"❌ {e}")
                return 0
        if text:
            print(text)
            tell(text)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Err as e:
        print(f"❌ {e}")
        sys.exit(1)
