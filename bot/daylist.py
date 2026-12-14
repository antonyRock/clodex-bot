"""Список дел на день в боте: проект жирным, его дела в цитате, под сообщением — номера (вид выбрал владелец, 2026-12-15).

- Данные — единая база дел: дела на этот день, встречи дня, для сегодняшнего дня ещё просроченные. Без ИИ.
- Номер → карточка дела: сделано, на завтра, другая дата, отменить. Правку пишет clodex-mcp (/api/tasks) — тот же код, что у кнопок
  пульта: сверяет, что дело не поменяли, закрытое переносит в архив, пересобирает пульты.
- Кнопка привязана к строке дела (digest): дело поменяли после показа — правки не будет.
- Встречи без номера: их закрывают итогами, а не кнопкой.
"""
import hashlib
import html
import json
import os
import re
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta

import reminders

WORKDIR = "__WORKDIR__"
TASKS_DIR = f"{WORKDIR}/01_Главный контекст/05_Задачи"
REGISTRY = f"{WORKDIR}/03_Проекты/00_Реестр проектов.md"
FILES = (("02_Рабочие.md", "Работа", "💼"), ("01_Личные.md", "Личное", "🏠"), ("03_Система.md", "Система", "⚙️"))
ICONS = json.loads('__ЗНАЧКИ_ПРОЕКТОВ__')   # код проекта → эмодзи
OWNER = "__ИМЯ__"
API = "http://127.0.0.1:8100/api/tasks"
DAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
DAYS_ACC = ["понедельник", "вторник", "среду", "четверг", "пятницу", "субботу", "воскресенье"]
SHORT = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
MAX_TASKS = 25
LINE = re.compile(r"^DAY_LIST:[ \t]*(.+?)[ \t]*$", re.M)
ASK = re.compile(r"^\s*(?:/day|(?:покажи\s+|какие\s+)?(?:мои\s+)?(?:список\s+дел|дела|задачи|план|что)(?:\s+у\s+меня)?)"
                 r"(?:\s+(?:на\s+)?(сегодня|завтра|послезавтра|" + "|".join(DAYS + ["среду", "пятницу", "субботу"]) + r"|\d{1,2}\.\d{1,2}))?\s*[?.!]?\s*$", re.I)


def today():
    """День — по месту владельца (reminders.owner_tz): в поездке «сегодня» наступает раньше."""
    return datetime.now(reminders.owner_tz()).date()


def parse_day(word):
    w = (word or "сегодня").strip().lower()
    t = today()
    if w in ("сегодня", "завтра", "послезавтра"):
        return t + timedelta(days=("сегодня", "завтра", "послезавтра").index(w))
    for names in (DAYS, DAYS_ACC):
        if w in names:
            return t + timedelta(days=(names.index(w) - t.weekday()) % 7)
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})", w)
    try:
        if m:
            d = date(t.year, int(m.group(2)), int(m.group(1)))
            return d if d >= t - timedelta(days=60) else d.replace(year=t.year + 1)
        return date.fromisoformat(w)
    except ValueError:
        return None


def asked(text):
    """Просьба показать дела на день → дата, иначе None. Голое «что» и «план» — не просьба."""
    m = ASK.match(text) if len(text) <= 60 and "\n" not in text else None
    if not m or (not m.group(1) and re.match(r"^\s*(?:что|план)\b", text, re.I)):
        return None
    return parse_day(m.group(1))


def projects():
    """Код → короткое название: из реестра, до первого «—», «:» или скобки."""
    out = {}
    try:
        for ln in open(REGISTRY, encoding="utf-8"):
            c = [x.strip() for x in ln.split("|")]
            if len(c) > 4 and re.fullmatch(r"[a-z0-9]+", c[1]):
                out[c[1]] = re.split(r"\s+—|:|\s+\(", c[2])[0].strip()
    except OSError:
        pass
    return out


def load():
    """Открытые записи со сроком: [{id, due, title, who, project, group, icon, kind, time, digest}]."""
    names, out = projects(), []
    for fn, sphere, icon in FILES:
        try:
            lines = open(f"{TASKS_DIR}/{fn}", encoding="utf-8").read().split("\n")
        except OSError:
            continue
        cur = None
        for ln in lines:
            m = re.match(r"^- \[(.)\] (\S+) · (.*)$", ln)
            if m:
                cur = None
                f = m.group(3).split(" · ")
                d = re.match(r"\d{4}-\d{2}-\d{2}", f[0])
                if m.group(1) in "x-*" or len(f) < 4 or not d:
                    continue
                code = f[1]
                cur = {"id": m.group(2), "status": m.group(1), "due": d.group(0), "title": " · ".join(f[2:-1]), "who": f[-1],
                       "group": names.get(code, code) if code != "—" else sphere, "icon": ICONS.get(code, icon),
                       "kind": "", "time": "", "digest": hashlib.sha256(ln.encode()).hexdigest()[:8]}
                out.append(cur)
            elif cur and ln.startswith("  - "):
                k, _, v = ln[4:].partition(":")
                if k in ("вид", "время"):
                    cur["kind" if k == "вид" else "time"] = v.strip()
            elif ln.strip():
                cur = None
    return out


def human(d):
    t = today()
    rel = {0: "Сегодня, ", 1: "Завтра, "}.get((d - t).days, "")
    s = f"{rel}{DAYS[d.weekday()]} {d.day} {reminders.MONTHS[d.month - 1]}"
    return s[0].upper() + s[1:]


def _who(t):
    return "" if OWNER.lower() in t["who"].lower() else f" <i>({html.escape(t['who'])})</i>"


def render(d):
    """(HTML сообщения, клавиатура или None)."""
    items = load()
    iso = d.isoformat()
    meets = sorted((t for t in items if t["kind"] == "встреча" and t["due"] == iso), key=lambda t: t["time"] or "99")
    tasks = [t for t in items if t["kind"] != "встреча" and t["due"] == iso]
    late = sorted((t for t in items if t["kind"] != "встреча" and t["due"] < iso), key=lambda t: t["due"]) if d == today() else []
    out, row, n = [f"📅 <b>{human(d)}</b>"], [], 0
    if meets:
        out.append("🤝 <b>Встречи</b>\n<blockquote>" + "\n\n".join(
            (f"<b>{html.escape(t['time'])}</b> " if t["time"] else "") + html.escape(t["title"]) for t in meets) + "</blockquote>")
    groups = {}
    for t in tasks:
        groups.setdefault((t["icon"], t["group"]), []).append(t)
    blocks = [(f"{icon} <b>{html.escape(name)}</b>", ts, False) for (icon, name), ts in groups.items()]
    if late:
        blocks.append(("🔥 <b>Просрочено</b>", late, True))
    for head, ts, is_late in blocks:
        ts = ts[:MAX_TASKS - n]
        if not ts:
            continue
        rows = []
        for t in ts:
            n += 1
            row.append({"text": str(n), "callback_data": f"dl:s:{t['id']}:{t['digest']}"})
            since = date.fromisoformat(t["due"])
            rows.append(f"{n}. {html.escape(t['title'])}{_who(t)}"
                        + (f" <i>с {since.day} {reminders.MONTHS[since.month - 1]}</i>" if is_late else ""))
        out.append(head + "\n<blockquote>" + "\n\n".join(rows) + "</blockquote>")
    if len(tasks) + len(late) > n:
        out.append(f"…и ещё {len(tasks) + len(late) - n}")
    if not meets and not n:
        out.append("Дел и встреч нет.")
    if n:
        out.append("Нажмите номер, чтобы закрыть или перенести.")
    text = "\n\n".join(out)
    while len(text) > 4000 and len(out) > 2:   # лимит Telegram: лучше без последнего блока, чем без сообщения
        out.pop(-2)
        text = "\n\n".join(out)
    shown = {int(x) for x in re.findall(r"(?:<blockquote>|\n\n)(\d+)\. ", text)}
    row = [b for b in row if int(b["text"]) in shown]
    return text, ({"inline_keyboard": [row[i:i + 5] for i in range(0, len(row), 5)]} if row else None)


def find(rid, digest):
    t = next((x for x in load() if x["id"] == rid), None)
    return t if t and t["digest"] == digest else None


GONE = "Это дело уже поменяли или закрыли. Покажите список ещё раз: «дела на сегодня»."


def card(rid, digest, dates=False):
    """Карточка дела с действиями; dates — выбор даты на неделю вперёд."""
    t = find(rid, digest)
    if not t:
        return GONE, None
    k = f"{rid}:{digest}"
    if dates:
        ds = [today() + timedelta(days=i) for i in range(1, 9)]
        b = [{"text": f"{SHORT[d.weekday()]} {d.day}.{d.month:02d}", "callback_data": f"dl:m:{k}:{d:%y%m%d}"} for d in ds]
        kb = [b[:4], b[4:], [{"text": "Без срока", "callback_data": f"dl:m:{k}:0"}]]
    else:
        kb = [[{"text": "✅ Сделано", "callback_data": f"dl:c:{k}"},
               {"text": "➡️ На завтра", "callback_data": f"dl:m:{k}:{today() + timedelta(days=1):%y%m%d}"}],
              [{"text": "📅 Другая дата", "callback_data": f"dl:d:{k}"}, {"text": "✖️ Отменить дело", "callback_data": f"dl:x:{k}"}]]
    return f"{t['icon']} <b>{html.escape(t['group'])}</b>\n{html.escape(t['title'])}", {"inline_keyboard": kb}


def post(body):
    """Правка через clodex-mcp. Возвращает None или текст ошибки."""
    req = urllib.request.Request(API, json.dumps(body, ensure_ascii=False).encode(),
                                 {"Content-Type": "application/json", "X-Clodex-Pult": "1"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return None if json.load(r).get("ok") else "база не приняла правку"
    except urllib.error.HTTPError as e:
        try:
            return json.load(e).get("error") or str(e)
        except Exception:
            return str(e)
    except Exception as e:
        return f"служба базы не ответила ({e})"


def act(action, rid, digest, arg=""):
    """Сделать правку. Возвращает (получилось, текст владельцу)."""
    t = find(rid, digest)
    if not t:
        return False, GONE
    expect = {"title": t["title"], "due": t["due"]}
    if action == "c":
        err, done = post({"op": "close", "rid": rid, "expect": expect}), "✅ Сделано"
    elif action == "x":
        err, done = post({"op": "cancel", "rid": rid, "expect": expect}), "✖️ Отменил"
    elif action == "m":
        if arg == "0":
            due, done = "без срока", "📅 Убрал срок"
        else:
            d = datetime.strptime(arg, "%y%m%d").date()
            due, done = d.isoformat(), f"➡️ Перенёс на {d.day} {reminders.MONTHS[d.month - 1]}"
        err = post({"op": "edit", "rid": rid, "fields": {"due": due}, "expect": expect})
    else:
        return False, "Неизвестная кнопка."
    return (False, f"⚠️ Не получилось: {err}") if err else (True, f"{done}: {t['title']}")


def system_note():
    return ("Список дел на день бот показывает сам, с кнопками. Если владелец просит дела, задачи или план на день (сегодня, завтра, дату), "
            "не перечисляй их сам: ответь одной строкой «DAY_LIST: сегодня» (или завтра, или ГГГГ-ММ-ДД) — бот пришлёт готовый список. ")
