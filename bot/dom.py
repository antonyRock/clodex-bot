#!/usr/bin/env python3
"""Умный дом Яндекса («Дом с Алисой») из бота: отчёт, включить-выключить, ночной климат. Без ИИ, лимиты Claude не тратит.

  dom.py report [дача]            — что в доме: температура, влажность, CO₂ по комнатам, что включено
  dom.py list [дача]              — все устройства дома с комнатами и тем, чем у них можно управлять
  dom.py on <устройство>          — включить
  dom.py off <устройство>         — выключить
  dom.py speed <устройство> <1-6> — скорость обдува (бризер, увлажнитель)
  dom.py temp <устройство> <0-30> — до скольки градусов греть входящий воздух (бризер)
  dom.py climate on|off           — ночное поддержание температуры в спальне
  dom.py climate status           — что сейчас: окно, цель, температура, скорость, когда следующий шаг
  dom.py climate tick [проба]     — шаг регулятора (таймер dom-climate, раз в 10 минут); проба — показать, ничего не меняя
  dom.py kids on|off|status       — расписание бризера в детской
  dom.py kids tick [проба]        — шаг расписания детской (тот же таймер dom-climate)

Ночной климат. В окне (по умолчанию 21:00–10:00) бризер держит в спальне цель по комнатному датчику:
бризер своих датчиков не имеет, греет входящий воздух до заданной температуры, поэтому регулятор меняет
скорость — теплее цели — сильнее поток свежего (более холодного) воздуха, холоднее — слабее.
Пока в комнате теплее цели, нагрев выключен совсем; опустилось до цели — нагрев включается на цель.
Выше порога CO₂ скорость не опускается ниже третьей: спальню надо проветривать, даже когда по теплу не нужно.
В начале окна прежние настройки бризера запоминаются и в конце окна возвращаются — днём он работает как раньше.
Выключили бризер руками среди ночи — регулятор отступает до следующего вечера и больше не включает.

Детская. Бризер «Толчек» своих показаний не отдаёт (в API поля есть, но в них нули даже на включённом
приборе — проверено 2026-12-31), отдельного датчика в комнате нет, поэтому детская работает по часам,
без обратной связи: 21:00 — нагрев выключить, продув на YKID_AIRSPEED (проветрить комнату к 21 °C);
23:00 — скорость YKID_SPEED и нагрев YKID_TEMP; 10:00 — бризер выключить. Настройки применяются один раз
на границе часа, а не каждые 10 минут: выключил или перекрутил руками — до следующей границы не трогаем.

Настройки — /root/.config/yandex-dom.env (600):
  YDOM_TOKEN   — токен Яндекса (права iot:view, iot:control)
  YDOM_SENSOR  — по какому датчику мерить («Датчик воздуха»)
  YDOM_DEVICE  — чем греть/проветривать («Бризер»)
  YDOM_TARGET  — цель, °C (21)
  YDOM_WINDOW  — окно работы (21:00-10:00)
  YDOM_SPEED   — наибольшая скорость ночью (4: пятая и шестая слышно)
  YDOM_CO2     — порог CO₂, ppm (1000)
  YDOM_HOME    — название дома в приложении («Мой дом»), YDOM_HOME2 — дачного
  YKID_DEVICE  — бризер в детской («Толчек»)
  YKID_AIR / YKID_WARM / YKID_OFF — часы расписания (21:00 / 23:00 / 10:00)
  YKID_AIRSPEED / YKID_SPEED / YKID_TEMP — скорость продува, ночная скорость, нагрев ночью (3 / 2 / 23)
Состояние регулятора — рядом, yandex-dom.state; замеры ночей — /root/Claude_кэш/dom-climate.csv. Названия устройств — как в приложении «Дом с Алисой».
Токен живёт около года; протух — в ответе будет «Яндекс не принял токен», новый получать по
04_Системные файлы/06_Доступы/Доступы.md, раздел «Умный дом Яндекса»."""
import json, os, sys, time, urllib.error, urllib.request
from datetime import datetime, timedelta

API = "https://api.iot.yandex.net/v1.0"
CONF = os.environ.get("YDOM_CONF") or "/root/.config/yandex-dom.env"
STATE = CONF.rsplit(".", 1)[0] + ".state"
LOG = os.environ.get("YDOM_LOG") or "/root/Claude_кэш/dom-climate.csv"   # замеры ночи: по ним видно, держится ли цель
SPEEDS = ["one", "two", "three", "four", "five", "six"]   # как Яндекс называет скорости обдува
NAMES = {v: str(i + 1) for i, v in enumerate(SPEEDS)}


class Err(Exception):
    pass


def conf():
    out = {"YDOM_SENSOR": "Датчик воздуха", "YDOM_DEVICE": "Бризер", "YDOM_TARGET": "21",
           "YDOM_WINDOW": "21:00-10:00", "YDOM_SPEED": "4", "YDOM_CO2": "1000", "YDOM_HOME": "Мой дом",
           "YKID_DEVICE": "Толчек", "YKID_AIR": "21:00", "YKID_WARM": "23:00", "YKID_OFF": "10:00",
           "YKID_AIRSPEED": "3", "YKID_SPEED": "2", "YKID_TEMP": "23"}
    try:
        with open(CONF, encoding="utf-8") as f:
            for line in f:
                k, eq, v = line.strip().partition("=")
                if eq and not k.startswith("#"):
                    out[k.strip()] = v.strip().strip('"')
    except OSError:
        raise Err("Нет настроек умного дома на сервере (/root/.config/yandex-dom.env).")
    if not out.get("YDOM_TOKEN"):
        raise Err("В настройках умного дома нет токена Яндекса.")
    return out


def state():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(st):
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.chmod(tmp, 0o600)
    os.replace(tmp, STATE)


def api(path, token, payload=None, tries=3):
    """Запрос к Яндексу. Сеть иногда рвёт соединение — повторяем, прежде чем ругаться."""
    data = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None
    last = ""
    for n in range(tries):
        req = urllib.request.Request(API + path, data=data,
                                     headers={"Authorization": "Bearer " + token,
                                              "Content-Type": "application/json"})
        try:
            return json.loads(urllib.request.urlopen(req, timeout=25).read())
        except urllib.error.HTTPError as e:
            body = (e.read() or b"")[:300].decode("utf-8", "replace")
            if e.code in (401, 403):
                raise Err("Яндекс не принял токен умного дома — нужен новый (см. Доступы, «Умный дом Яндекса»).")
            last = f"Яндекс ответил {e.code}: {body}"
        except OSError as e:
            last = f"Нет связи с Яндексом ({e})."
        time.sleep(1.5 * (n + 1))
    raise Err(last or "Яндекс не отвечает.")


def house(token):
    """Весь дом одним запросом: устройства с комнатой, домом и текущими значениями."""
    d = api("/user/info", token)
    homes = {h["id"]: (h.get("name") or "").strip() for h in d.get("households", [])}
    rooms = {r["id"]: (r.get("name") or "").strip() for r in d.get("rooms", [])}
    out = []
    for x in d.get("devices", []):
        x["_home"] = homes.get(x.get("household_id"), "")
        x["_room"] = rooms.get(x.get("room"), "")
        out.append(x)
    return out, d.get("scenarios", [])


def pick(devs, name, home=None):
    """Найти устройство по части названия. Двусмысленность не угадываем — просим уточнить."""
    n = name.strip().lower()
    hit = [x for x in devs if n in x["name"].lower() and (not home or x["_home"] == home)]
    if not hit:
        hit = [x for x in devs if n in x["name"].lower()]
    if not hit:
        raise Err(f"В доме нет устройства «{name}».")
    if len(hit) > 1:
        where = "; ".join(f"{x['name']} — {x['_room'] or 'без комнаты'} ({x['_home']})" for x in hit[:6])
        raise Err(f"Под «{name}» подходит несколько: {where}. Уточните комнату.")
    return hit[0]


def live(token, dev):
    """Свежее состояние одного устройства: в общем списке значения бывают с запозданием."""
    d = api("/devices/" + dev["id"], token)
    caps, props = {}, {}
    for c in d.get("capabilities", []):
        s = c.get("state") or {}
        if s.get("instance"):
            caps[s["instance"]] = s.get("value")
    for p in d.get("properties", []):
        s = p.get("state") or {}
        if s.get("instance"):
            props[s["instance"]] = s.get("value")
    return {"name": d.get("name"), "online": d.get("state") == "online", "caps": caps, "props": props}


def act(token, dev, actions):
    """Отправить команды устройству и вернуть, что Яндекс ответил по каждой."""
    r = api("/devices/actions", token, {"devices": [{"id": dev["id"], "actions": actions}]})
    bad = []
    for d in r.get("devices", []):
        for c in d.get("capabilities", []):
            st = (c.get("state") or {}).get("action_result") or {}
            if st.get("status") != "DONE":
                bad.append(st.get("error_message") or st.get("error_code") or "не выполнено")
    if bad:
        raise Err("Устройство не приняло команду: " + "; ".join(bad))


def a_onoff(v):
    return {"type": "devices.capabilities.on_off", "state": {"instance": "on", "value": bool(v)}}


def a_speed(n):
    return {"type": "devices.capabilities.mode", "state": {"instance": "fan_speed", "value": SPEEDS[n - 1]}}


def a_temp(v):
    return {"type": "devices.capabilities.range", "state": {"instance": "temperature", "value": float(v)}}


def znak(v, unit="", digits=1):
    return "—" if v is None else f"{round(float(v), digits)}{unit}"


def window(cfg, now):
    """Границы ночного окна вокруг текущего момента. Окно переходит через полночь."""
    a, _, b = cfg["YDOM_WINDOW"].partition("-")
    sh, sm = (int(x) for x in a.strip().split(":"))
    eh, em = (int(x) for x in b.strip().split(":"))
    start = now.replace(hour=sh, minute=sm, second=0, microsecond=0)
    end = now.replace(hour=eh, minute=em, second=0, microsecond=0)
    if end <= start:            # 21:00–10:00 — конец уже назавтра
        if now < end:
            start -= timedelta(days=1)
        else:
            end += timedelta(days=1)
    return start, end


def report(cfg, devs, home):
    """Короткий отчёт по дому: воздух по комнатам и что сейчас включено."""
    mine = [x for x in devs if x["_home"] == home]
    if not mine:
        raise Err(f"В аккаунте нет дома «{home}».")
    rows, on = [], []
    for x in sorted(mine, key=lambda y: (y["_room"] or "яя", y["name"])):
        props = {}
        for p in x.get("properties", []):
            s = p.get("state") or {}
            if s.get("instance") and s.get("value") is not None:
                props[s["instance"]] = s["value"]
        t, h, co2 = props.get("temperature"), props.get("humidity"), props.get("co2_level")
        if not t and not h and not co2:
            t = h = co2 = None        # всё по нулям — устройство не на связи, показаний нет
        if t is not None or h is not None or co2 is not None:
            part = [f"{x['_room'] or 'без комнаты'} — {x['name']}"]
            if t is not None:
                part.append(znak(t, " °C"))
            if h is not None:
                part.append(znak(h, "%"))
            if co2 is not None:
                part.append(f"CO₂ {int(co2)}" + (" ⚠️" if co2 >= int(cfg["YDOM_CO2"]) else ""))
            if props.get("battery_level") is not None and props["battery_level"] <= 20:
                part.append(f"⚠️ батарея {int(props['battery_level'])}%")
            rows.append(" · ".join(part))
        for c in x.get("capabilities", []):
            s = c.get("state") or {}
            if s.get("instance") == "on" and s.get("value") is True:
                on.append(f"{x['name']} ({x['_room'] or 'без комнаты'})")
    out = [f"🏠 {home}", ""]
    out += ["🌡 Воздух:"] + ["- " + r for r in rows] if rows else ["Датчиков с показаниями нет."]
    out += ["", "🔌 Включено: " + (", ".join(on) if on else "ничего")]
    return "\n".join(out)


def speed_for(t, target, co2, cfg):
    """Какая скорость нужна: чем теплее цели, тем сильнее поток свежего воздуха."""
    top = int(cfg["YDOM_SPEED"])
    d = t - target
    n = 4 if d > 1.5 else 3 if d > 0.7 else 2 if d > 0.2 else 1
    n = min(n, top)
    if co2 is not None and co2 >= int(cfg["YDOM_CO2"]):
        n = max(n, min(3, top))      # душно — проветриваем, даже если по теплу не надо
    return n


def climate_tick(cfg, token, talk=False, dry=False):
    """Шаг регулятора. Возвращает строку для журнала; таймер запускает это раз в 10 минут.
    dry — проба: считаем и показываем, ничего не трогаем и не запоминаем."""
    st = state()
    now = datetime.now()
    start, end = window(cfg, now)
    inwin = start <= now < end
    devs, _ = house(token)
    dev = pick(devs, cfg["YDOM_DEVICE"], cfg["YDOM_HOME"])
    if not st.get("on"):
        return "Ночной климат выключен."
    if not inwin:
        if st.get("night"):          # окно кончилось — вернуть дневные настройки
            was = st.get("was") or {}
            acts = []
            if was.get("on") is not None:
                acts.append(a_onoff(was["on"]))
            if was.get("fan_speed") in SPEEDS:
                acts.append(a_speed(SPEEDS.index(was["fan_speed"]) + 1))
            if was.get("temperature") is not None:
                acts.append(a_temp(was["temperature"]))
            if acts and not dry:
                act(token, dev, acts)
                st.update(night=False, was={}, paused=False)
                save_state(st)
            return ("Проба: утро — " if dry else "Утро: ") + "бризеру вернул дневные настройки."
        return f"Не ночь — регулятор спит до {start.strftime('%H:%M')}."
    cur = live(token, dev)
    if st.get("night") and st.get("paused"):
        return "Бризер выключен руками — до вечера не трогаю."
    if not st.get("night"):          # вечер — запомнить, что было, и начать
        st.update(night=True, paused=False,
                  was={"on": cur["caps"].get("on"), "fan_speed": cur["caps"].get("fan_speed"),
                       "temperature": cur["caps"].get("temperature")})
    elif cur["caps"].get("on") is False:
        st["paused"] = True
        if not dry:
            save_state(st)
        if talk:
            return "Бризер выключен руками — до вечера не трогаю."
        return "paused"
    sens = pick(devs, cfg["YDOM_SENSOR"], cfg["YDOM_HOME"])
    s = live(token, sens)
    t, co2 = s["props"].get("temperature"), s["props"].get("co2_level")
    if not s["online"] or t is None:
        st["night"] = True
        if not dry:
            save_state(st)
        return f"⚠️ Датчик «{sens['name']}» молчит — регулировать нечем."
    target = float(cfg["YDOM_TARGET"])
    want = speed_for(float(t), target, co2, cfg)
    acts, what = [], []
    if cur["caps"].get("on") is not True:
        acts.append(a_onoff(True)); what.append("включил")
    if cur["caps"].get("fan_speed") != SPEEDS[want - 1]:
        acts.append(a_speed(want)); what.append(f"скорость {want}")
    # Пока в комнате теплее цели, греть нечего — нагрев выключаем совсем (решение Антона, 2026-12-31).
    # Опустилось до цели — включаем нагрев на цель, чтобы к утру не выстудить спальню.
    warm = None
    if float(t) > target + 0.2:
        warm = 0.0
    elif float(t) <= target:
        warm = target
    if warm is not None and cur["caps"].get("temperature") != warm:
        acts.append(a_temp(warm))
        what.append("нагрев выключил" if warm == 0 else f"нагрев до {znak(warm, ' °C', 0)}")
    if acts and not dry:
        act(token, dev, acts)
    if not dry:
        st["last"] = now.strftime("%Y-%m-%d %H:%M")
        st["last_t"] = round(float(t), 1)
        save_state(st)
        try:    # журнал замеров: по нему считаем, сколько ночи держалась цель
            new = not os.path.exists(LOG)
            with open(LOG, "a", encoding="utf-8") as f:
                if new:
                    f.write("время;температура;цель;CO2;скорость\n")
                f.write(f"{now:%Y-%m-%d %H:%M};{round(float(t), 1)};{target};{int(co2) if co2 else ''};{want}\n")
        except OSError:
            pass
    tail = (", ".join(what) if what else "всё как надо")
    if dry:
        tail = "сделал бы: " + tail
    return f"В спальне {znak(t, ' °C')}, цель {znak(target, ' °C', 0)}, CO₂ {int(co2) if co2 else '—'} → {tail}."


PHASES = {"air": "продув", "warm": "тепло на ночь", "off": "выключено"}


def kids_phase(cfg, now):
    """Какой кусок суток идёт в детской и когда он начался. Границы — три часа из настроек."""
    best = None
    for key, name in (("YKID_OFF", "off"), ("YKID_AIR", "air"), ("YKID_WARM", "warm")):
        hh, mm = (int(x) for x in cfg[key].strip().split(":"))
        for day in (0, -1):
            t = (now + timedelta(days=day)).replace(hour=hh, minute=mm, second=0, microsecond=0)
            if t <= now and (best is None or t > best[0]):
                best = (t, name)
    return best[1], best[0]


def kids_next(cfg, now):
    """Ближайшая будущая граница расписания — для статуса."""
    best = None
    for key in ("YKID_OFF", "YKID_AIR", "YKID_WARM"):
        hh, mm = (int(x) for x in cfg[key].strip().split(":"))
        for day in (0, 1):
            t = (now + timedelta(days=day)).replace(hour=hh, minute=mm, second=0, microsecond=0)
            if t > now and (best is None or t < best):
                best = t
    return best


def kids_wanted(cfg, phase):
    """Что должно стоять на бризере в этот кусок суток: включён, скорость, нагрев."""
    if phase == "air":        # вечером гоним свежий воздух без подогрева — остудить комнату к 21 °C
        return True, int(cfg["YKID_AIRSPEED"]), 0.0
    if phase == "warm":       # ночью тихая скорость и тёплый воздух
        return True, int(cfg["YKID_SPEED"]), float(cfg["YKID_TEMP"])
    return False, None, None  # днём прибор не нужен


def kids_tick(cfg, token, dry=False):
    """Шаг расписания детской. Настройки ставим один раз на границе часа: между границами
    прибор в руках хозяев. Возвращает строку для журнала."""
    st = state()
    now = datetime.now()
    if not st.get("kids_on"):
        return "Расписание детской выключено."
    phase, since = kids_phase(cfg, now)
    mark = since.strftime("%Y-%m-%d %H:%M") + " " + phase
    if st.get("kids_mark") == mark:
        return f"Детская: {PHASES[phase]} с {since.strftime('%H:%M')} — уже выставлено."
    devs, _ = house(token)
    dev = pick(devs, cfg["YKID_DEVICE"], cfg["YDOM_HOME"])
    cur = live(token, dev)
    on, speed, warm = kids_wanted(cfg, phase)
    acts, what = [], []
    if cur["caps"].get("on") is not on:
        acts.append(a_onoff(on)); what.append("включил" if on else "выключил")
    if on:
        if cur["caps"].get("fan_speed") != SPEEDS[speed - 1]:
            acts.append(a_speed(speed)); what.append(f"скорость {speed}")
        if cur["caps"].get("temperature") != warm:
            acts.append(a_temp(warm))
            what.append("нагрев выключил" if warm == 0 else f"нагрев до {znak(warm, ' °C', 0)}")
    if acts and not dry:
        act(token, dev, acts)
    if not dry:
        st["kids_mark"] = mark
        st["kids_last"] = now.strftime("%Y-%m-%d %H:%M")
        save_state(st)
    tail = ", ".join(what) if what else "всё как надо"
    if dry:
        tail = "сделал бы: " + tail
    return f"Детская, {PHASES[phase]} с {since.strftime('%H:%M')} → {tail}."


def kids_status(cfg, token):
    st = state()
    now = datetime.now()
    phase, since = kids_phase(cfg, now)
    lines = ["🧒 Расписание детской: " + ("включено" if st.get("kids_on") else "выключено"),
             f"{cfg['YKID_AIR']} — нагрев 0 и продув на скорости {cfg['YKID_AIRSPEED']}; "
             f"{cfg['YKID_WARM']} — скорость {cfg['YKID_SPEED']} и нагрев {cfg['YKID_TEMP']} °C; "
             f"{cfg['YKID_OFF']} — выключить.",
             f"Сейчас {PHASES[phase]} (с {since.strftime('%H:%M')}), дальше {kids_next(cfg, now).strftime('%d.%m %H:%M')}.",
             "Своего датчика в детской нет — расписание идёт по часам, температуру в комнате я не вижу."]
    if st.get("kids_last"):
        lines.append(f"Последний шаг {st['kids_last']}.")
    try:
        dev = pick(house(token)[0], cfg["YKID_DEVICE"], cfg["YDOM_HOME"])
        c = live(token, dev)["caps"]
        lines.append(f"Бризер «{dev['name']}»: {'включён' if c.get('on') else 'выключен'}, "
                     f"скорость {NAMES.get(c.get('fan_speed'), '—')}, нагрев до {znak(c.get('temperature'), ' °C', 0)}.")
    except Err as e:
        lines.append("⚠️ " + str(e))
    return "\n".join(lines)


def climate_status(cfg, token):
    st = state()
    now = datetime.now()
    start, end = window(cfg, now)
    inwin = start <= now < end
    lines = ["🌙 Ночной климат: " + ("включён" if st.get("on") else "выключен"),
             f"Окно {cfg['YDOM_WINDOW']}, цель {cfg['YDOM_TARGET']} °C в спальне по «{cfg['YDOM_SENSOR']}».",
             "Сейчас " + ("окно идёт" if inwin else f"вне окна, ближайшее начало {start.strftime('%d.%m %H:%M')}") + "."]
    if st.get("paused"):
        lines.append("⚠️ Бризер выключили руками — регулятор отступил до вечера.")
    if st.get("last"):
        lines.append(f"Последний шаг {st['last']}, было {st.get('last_t')} °C.")
    try:
        devs, _ = house(token)
        dev = pick(devs, cfg["YDOM_DEVICE"], cfg["YDOM_HOME"])
        c = live(token, dev)["caps"]
        lines.append(f"Бризер: {'включён' if c.get('on') else 'выключен'}, "
                     f"скорость {NAMES.get(c.get('fan_speed'), '—')}, нагрев до {znak(c.get('temperature'), ' °C', 0)}.")
    except Err as e:
        lines.append("⚠️ " + str(e))
    return "\n".join(lines)


def main():
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        return 2
    try:
        cfg = conf()
        token = cfg["YDOM_TOKEN"]
        cmd = a[0]
        if cmd == "climate":
            sub = a[1] if len(a) > 1 else "status"
            if sub in ("on", "off"):
                st = state()
                st["on"] = sub == "on"
                if sub == "off" and st.get("night"):
                    st.update(night=False, was={}, paused=False)
                save_state(st)
                print("Ночной климат " + ("включён. " + climate_tick(cfg, token, talk=True) if sub == "on" else "выключен, бризер оставил как есть."))
                return 0
            if sub == "tick":
                print(climate_tick(cfg, token, dry="проба" in a))
                return 0
            print(climate_status(cfg, token))
            return 0
        if cmd == "kids":
            sub = a[1] if len(a) > 1 else "status"
            if sub in ("on", "off"):
                st = state()
                st["kids_on"] = sub == "on"
                if sub == "off":
                    st.pop("kids_mark", None)
                save_state(st)
                print("Расписание детской " + ("включено. " + kids_tick(cfg, token)
                                              if sub == "on" else "выключено, бризер оставил как есть."))
                return 0
            if sub == "tick":
                print(kids_tick(cfg, token, dry="проба" in a))
                return 0
            print(kids_status(cfg, token))
            return 0
        home = cfg.get("YDOM_HOME2", "") if (len(a) > 1 and a[-1].lower() in ("дача", "дачa")) else cfg["YDOM_HOME"]
        devs, _ = house(token)
        if cmd == "report":
            print(report(cfg, devs, home))
            return 0
        if cmd == "list":
            for x in sorted((d for d in devs if d["_home"] == home), key=lambda y: (y["_room"] or "яя", y["name"])):
                caps = sorted({c["type"].split(".")[-1] for c in x.get("capabilities", [])})
                print(f"{x['_room'] or 'без комнаты'} · {x['name']} · {', '.join(caps) or 'только показания'}")
            return 0
        if cmd in ("on", "off") and len(a) > 1:
            dev = pick(devs, " ".join(a[1:]), home)
            act(token, dev, [a_onoff(cmd == "on")])
            print(f"{dev['name']} ({dev['_room']}) — {'включил' if cmd == 'on' else 'выключил'}.")
            return 0
        if cmd == "speed" and len(a) > 2:
            n = int(a[-1])
            if not 1 <= n <= 6:
                raise Err("Скорость бывает от 1 до 6.")
            dev = pick(devs, " ".join(a[1:-1]), home)
            act(token, dev, [a_speed(n)])
            print(f"{dev['name']} — скорость {n}.")
            return 0
        if cmd == "temp" and len(a) > 2:
            v = float(a[-1].replace(",", "."))
            if not 0 <= v <= 30:
                raise Err("Нагрев задаётся от 0 до 30 °C.")
            dev = pick(devs, " ".join(a[1:-1]), home)
            act(token, dev, [a_temp(v)])
            print(f"{dev['name']} — греет входящий воздух до {znak(v, ' °C', 0)}.")
            return 0
        print(__doc__)
        return 2
    except Err as e:
        print(str(e))
        return 1


if __name__ == "__main__":
    sys.exit(main())
