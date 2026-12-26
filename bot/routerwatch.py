"""Сообщения владельцу «📺 <устройство> открыл YouTube» с кнопкой «🚫 Закрыть интернет» (С-311, 2026-12-25).

Раз в минуту бот спрашивает агента на роутере (router_relay.py → mac/router_agent.py, команда events), не открывали ли
устройства из списка слежения YouTube. Сам агент отдаёт событие не чаще раза в 30 минут на устройство и только один раз.
Кнопка закрывает интернет только этому устройству (тот же block, что и словами), после — кнопка «✅ Вернуть интернет».
Нажимает только владелец (bot.handle_callback: private_owner).
"""
import json, re, subprocess, time, urllib.error, urllib.request

RELAY = "http://127.0.0.1:8097/enqueue"
POLL = 60          # раз в столько секунд спрашивать роутер
STALE = 3 * 3600   # событие старше — бот лежал; не присылать задним числом
MAC = re.compile(r"([0-9a-f]{2}:){5}[0-9a-f]{2}")


def fetch(timeout=75):
    """События с роутера: список словарей или [] (агент не на связи, старая версия агента — молча)."""
    req = urllib.request.Request(RELAY, headers={"Content-Type": "application/json"},
                                 data=json.dumps({"action": "events", "args": [], "tz": time.localtime().tm_gmtoff}).encode())
    try:
        r = json.loads(urllib.request.urlopen(req, timeout=timeout).read())
    except (urllib.error.URLError, OSError, ValueError):
        return []
    if not r.get("ok"):
        return []
    try:
        ev = json.loads(r.get("text") or "[]")
    except ValueError:
        return []
    return [e for e in ev if isinstance(e, dict) and MAC.fullmatch(str(e.get("mac", "")))]


def text(e, now=None):
    now = now or time.time()
    ts = float(e.get("ts") or now)
    t = time.strftime("%H:%M", time.localtime(ts))
    if time.localtime(ts).tm_yday != time.localtime(now).tm_yday:
        t += time.strftime(" %d.%m", time.localtime(ts))
    return f"{e.get('icon') or '📺'} {e.get('name') or e['mac']} открыл {e.get('what') or 'YouTube'}, {t}"


def fresh(e, now=None):
    return (now or time.time()) - float(e.get("ts") or 0) < STALE


def kb_block(mac):
    return {"inline_keyboard": [[{"text": "🚫 Закрыть интернет", "callback_data": f"rw:b:{mac}"}]]}


def kb_unblock(mac):
    return {"inline_keyboard": [[{"text": "✅ Вернуть интернет", "callback_data": f"rw:u:{mac}"}]]}


def parse_button(data):
    """«rw:b:<MAC>» → ("block", MAC); «rw:u:<MAC>» → ("unblock", MAC); иначе None."""
    p = data.split(":", 2)
    if len(p) != 3 or p[0] != "rw" or p[1] not in ("b", "u") or not MAC.fullmatch(p[2]):
        return None
    return ("block" if p[1] == "b" else "unblock"), p[2]


def run_button(router_cmd, action, mac):
    """Выполнить block / unblock через router_cmd.py (как словами). Возвращает (ok, ответ роутера)."""
    try:
        r = subprocess.run(router_cmd.split() + [action, mac], capture_output=True, text=True, timeout=90)
        return r.returncode == 0, (r.stdout or r.stderr or "Пустой ответ.").strip()
    except Exception as e:
        return False, f"Роутер не ответил: {e}"
