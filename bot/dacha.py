#!/usr/bin/env python3
"""Отопление на даче: отчёт и режимы реле Sonoff через облако eWeLink. Без ИИ, лимиты Claude не тратит.

  dacha.py report            — отчёт по своему дому: температура по комнатам, что греет, бойлер, связь
  dacha.py report все        — отчёт по всем домам аккаунта (только чтение)
  dacha.py mode зимний       — все реле: включать ниже 5, выключать выше 7 °C; бойлер выключить
  dacha.py mode комфорт      — 23 / 24 °C, у комнат из EWL_HOME_COMFORT — свои границы; бойлер включить
  dacha.py mode прогрев      — 26 / 27 °C; бойлер включить
  dacha.py mode <режим> мама — то же во втором доме; зимний там: греть только комнаты с водой, остальные реле выключить; бойлер не трогает
  dacha.py mode <режим> [мама] проба — показать, что изменится, ничего не меняя

Меняет только реле отопления (THR316D/THR320D — тип 181, TH10/TH16 — тип 15) и розетку EWL_BOILER. Другие розетки (интернет, свет) не трогает.
Второй дом — чужой аккаунт с общим доступом: менять по прямому решению владельца бота (2026-12-26), хозяев предупредить.
Границы хранит само реле: защита от мороза работает и без интернета. После записи всё перечитывается и сверяется.
Настройки — /root/.config/ewelink.env (600): EWL_LOGIN, EWL_PASS, EWL_COUNTRY=+7, EWL_HOME, EWL_BOILER;
EWL_HOME_COMFORT="Детская=24-26" — комнаты своего дома с другими границами в «Комфорте»;
EWL_HOME2, EWL_HOME2_WINTER="Кухня=3-6,Ванная=4-6" — комнаты с водой второго дома. Ключ входа — рядом, .token.
Облако пускает один вход на приложение: вход с другого компьютера гасит ключ — тогда скрипт входит заново сам."""
import base64, copy, fcntl, json, os, sys, time, urllib.error, urllib.parse, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ewelink_sign import APPID, REGIONS, sign

CONF = os.environ.get("EWL_CONF") or "/root/.config/ewelink.env"
MODES = {"зимний": (5.0, 7.0, "off"), "комфорт": (23.0, 24.0, "on"), "прогрев": (26.0, 27.0, "on")}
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


def report(home, devs, boiler_name, second=False, comfort=None):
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
    off = []
    for d in hs:
        p, l, t = d["params"], limits(d), num(d["params"].get("currentTemperature"))
        temp = "— °C" if t is None else f"{g(t)} °C"
        if not d.get("online"):
            out.append(f"⚠️ {d.get('name')} — не в сети, последнее {temp}")
        else:
            out.append(f"{'🔥' if p.get('switch') == 'on' else '⚪️'} {d.get('name')} — {temp}" + (f" ({g(l[0])}–{g(l[1])})" if l and l[2] else ""))
        if not l or not l[2]:
            off.append(d.get("name"))
    if off and second:
        out += ["", "ℹ️ «Авто» выключено: " + ", ".join(off)]
    elif off:
        out += ["", "⚠️ «Авто» выключено, защиты от мороза нет: " + (", ".join(off) if len(off) < len(hs) else "все реле")]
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
    out = [f"{'✅' if done == len(hs) else '⚠️'} **{home}: режим «{name.capitalize()}» — {done} из {len(hs)} реле**"]
    if second and name == "зимний":
        out.append("Греются только комнаты с водой: " + ", ".join(f"{d['name']} {g(want(d)[0])}–{g(want(d)[1])} °C" for d in hs if want(d)) + "; остальные выключены")
    else:
        own = [f"{d['name']} {g(want(d)[0])}–{g(want(d)[1])}" for d in hs if want(d) != MODES[name][:2]]
        out.append(f"Включать ниже {g(MODES[name][0])}, выключать выше {g(MODES[name][1])} °C" + ("; " + ", ".join(own) if own else ""))
    out += [f"⚠️ {d['name']} — {bad.get(d['deviceid'], 'не подтвердило')}" for d in hs if not matches(d, want(d))]
    b_ok = not sw or (bool(b) and bool(b.get("online")) and outlet(b) == sw)
    if sw:
        out.append(f"🚿 Бойлер {'включён' if sw == 'on' else 'выключен'}" if b_ok
                   else "⚠️ Бойлер не переключился" + ("" if b and b.get("online") else ": не в сети" if b else ": не нашёл розетку"))
    return "\n".join(out + ["", report(home, devs, cl.c["EWL_BOILER"], second, {} if second else rooms(cl, "EWL_HOME_COMFORT"))]), done == len(hs) and b_ok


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
    print(__doc__)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Err as e:
        print(f"❌ {e}")
        sys.exit(1)
