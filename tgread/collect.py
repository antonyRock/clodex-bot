#!/usr/bin/env python3
"""Сборщик Telegram владельца — раз в 10 минут (таймер tg-collect), без ИИ, только чтение.

1. Новые сообщения из чатов рабочих папок Telegram (__TG_РАБОЧИЕ_ПАПКИ__) → /root/Claude_кэш/tg-live/inbox/<дата>.jsonl
   (кэш сервера, в синхронизацию не попадает). Их раз в час разбирает review.py.
2. Непрочитанные отметки и ответы владельцу из ЛЮБЫХ чатов → сразу в бот (по одному разу на сообщение).

Темп человека: один процесс (замок), пауза 1,5–4 с между чатами, без выгрузки истории:
чат, увиденный впервые, читается с текущего момента. FloodWait — стоп до срока, который назвал Telegram, и сообщение в бот.
"""
import asyncio, fcntl, html, json, os, random, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from telethon import errors, functions, types, utils   # noqa: E402
from tg_common import client   # noqa: E402

MSK = timezone(timedelta(hours=3))
CACHE = "/root/Claude_кэш/tg-live"
STATE = f"{CACHE}/state.json"
INBOX = f"{CACHE}/inbox"
FOLDERS = json.loads("""__TG_РАБОЧИЕ_ПАПКИ__""")   # названия папок Telegram, чаты которых собираем
TOKEN = os.environ["TG_TOKEN"]
CHAT = os.environ.get("TG_CHAT", "__TG_ID__")
MAX_PER_CHAT = 200       # больше за 10 минут — значит, чат «взорвался»; берём последние 200
MAX_ALERTS = 8           # отметок за один проход отдельными сообщениями; остальные — одной строкой


def log(*a):
    print(datetime.now(MSK).strftime("%Y-%m-%d %H:%M:%S"), *a, flush=True)


def send(text, url=None):
    """Сообщение владельцу в бот: HTML Telegram, при ошибке разметки — простым текстом."""
    data = {"chat_id": CHAT, "text": text[:4000], "parse_mode": "HTML", "disable_web_page_preview": "true"}
    if url:
        data["reply_markup"] = json.dumps({"inline_keyboard": [[{"text": "Открыть в Telegram", "url": url}]]})
    try:
        urllib.request.urlopen(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                               urllib.parse.urlencode(data).encode(), timeout=30)
    except Exception as e:
        log("send html fail", repr(e))
        data.pop("parse_mode")
        data["text"] = html.unescape(text.replace("<b>", "").replace("</b>", "").replace("<i>", "").replace("</i>", ""))[:4000]
        urllib.request.urlopen(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                               urllib.parse.urlencode(data).encode(), timeout=30)


def load():
    try:
        st = json.load(open(STATE, encoding="utf-8"))
    except (OSError, ValueError):
        st = {}
    st.setdefault("last", {})       # id чата → последний собранный id сообщения
    st.setdefault("alerted", [])    # «чат:сообщение», о которых уже сообщили
    return st


def save(st):
    st["alerted"] = st["alerted"][-1000:]
    tmp = STATE + ".tmp"
    json.dump(st, open(tmp, "w", encoding="utf-8"), ensure_ascii=False)
    os.replace(tmp, STATE)


def title(f):
    t = getattr(f, "title", "")
    return getattr(t, "text", t) or ""


def link(entity, msg_id):
    if isinstance(entity, types.Channel):
        if getattr(entity, "username", None):
            return f"https://t.me/{entity.username}/{msg_id}"
        return f"https://t.me/c/{entity.id}/{msg_id}"
    return None   # обычные группы и личные чаты ссылок на сообщение не имеют


def body(m):
    t = (m.message or "").strip()
    if m.media and not isinstance(m.media, types.MessageMediaWebPage):
        kind = ("фото" if m.photo else "видео" if m.video else "голосовое" if m.voice else "стикер" if m.sticker
                else f"файл {m.file.name}" if m.file and m.file.name else "вложение")
        t = f"[{kind}] {t}".strip()
    return t


def sender_name(m, users=None):
    s = m.sender
    if s is None and users is not None:
        s = users.get(getattr(m.from_id, "user_id", None))
    return utils.get_display_name(s) if s else "?"


async def run(st):
    k = client()
    await k.connect()
    try:
        if not await k.is_user_authorized():
            day = datetime.now(MSK).strftime("%Y-%m-%d")
            if st.get("auth_warned") != day:
                send("⚠️ <b>Сбор Telegram остановлен</b>\n\nСеанс на сервере завершён (вышли в «Устройствах» или Telegram его сбросил). "
                     "Чтобы вернуть — войти заново с Mac: «войди в Telegram на сервере».")
                st["auth_warned"] = day
            return
        st.pop("auth_warned", None)
        me = await k.get_me()

        work = {}   # id чата → папка
        flt = await k(functions.messages.GetDialogFiltersRequest())
        for f in getattr(flt, "filters", flt):
            if isinstance(f, (types.DialogFilter, types.DialogFilterChatlist)) and title(f) in FOLDERS:
                for p in list(f.include_peers) + list(f.pinned_peers):
                    work.setdefault(utils.get_peer_id(p), title(f))

        day_file = f"{INBOX}/{datetime.now(MSK):%Y-%m-%d}.jsonl"
        new, alerts = 0, []
        async for d in k.iter_dialogs(limit=400):
            pid, top = d.id, (d.message.id if d.message else 0)
            if pid in work:
                last = st["last"].get(str(pid))
                if last is None and not st.get("init_done"):
                    st["last"][str(pid)] = top    # самый первый проход: читаем с этого момента, историю не выгружаем
                elif last is None or top > last:
                    await asyncio.sleep(random.uniform(1.5, 4))
                    if last is None:   # чат впервые поднялся в списке (новое сообщение) — берём последние 20 минут
                        since = datetime.now(timezone.utc) - timedelta(minutes=20)
                        msgs = [m async for m in k.iter_messages(d.entity, limit=50) if m.date > since]
                    else:
                        msgs = [m async for m in k.iter_messages(d.entity, min_id=last, limit=MAX_PER_CHAT)]
                    with open(day_file, "a", encoding="utf-8") as out:
                        for m in reversed(msgs):
                            if isinstance(m, types.MessageService):
                                continue
                            rec = {"chat": d.name, "chat_id": pid, "folder": work[pid], "id": m.id,
                                   "date": m.date.astimezone(MSK).strftime("%Y-%m-%d %H:%M"),
                                   "from": "я" if m.out else sender_name(m), "text": body(m),
                                   "reply_to": getattr(m.reply_to, "reply_to_msg_id", None),
                                   "mention": bool(m.mentioned), "link": link(d.entity, m.id)}
                            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
                            new += 1
                    st["last"][str(pid)] = top
            if getattr(d, "unread_mentions_count", 0):
                await asyncio.sleep(random.uniform(1.5, 4))
                res = await k(functions.messages.GetUnreadMentionsRequest(
                    peer=d.input_entity, offset_id=0, add_offset=0, limit=20, max_id=0, min_id=0))
                users = {u.id: u for u in getattr(res, "users", [])}
                for m in reversed(res.messages):
                    key = f"{pid}:{m.id}"
                    if key in st["alerted"] or getattr(m, "out", False):
                        continue
                    st["alerted"].append(key)
                    reply = getattr(m.reply_to, "reply_to_msg_id", None)
                    alerts.append({"chat": d.name, "from": sender_name(m, users), "text": body(m),
                                   "date": m.date.astimezone(MSK).strftime("%d.%m %H:%M"),
                                   "kind": "ответ вам" if reply else "отметка", "link": link(d.entity, m.id)})
        st["init_done"] = True
        for a in alerts[:MAX_ALERTS]:
            icon = "↩️" if a["kind"] == "ответ вам" else "🔔"
            text = a["text"] if len(a["text"]) <= 700 else a["text"][:700] + "…"
            send(f"{icon} <b>{html.escape(a['chat'])}</b> · {html.escape(a['kind'])}\n\n"
                 f"<b>{html.escape(a['from'])}</b>, {a['date']}:\n{html.escape(text)}", a["link"])
        if len(alerts) > MAX_ALERTS:
            rest = sorted({a["chat"] for a in alerts[MAX_ALERTS:]})
            send(f"🔔 Ещё отметок: {len(alerts) - MAX_ALERTS} — в чатах: {html.escape(', '.join(rest))}")
        log("ok: чатов в папках", len(work), "новых сообщений", new, "отметок", len(alerts))
    finally:
        await k.disconnect()


def main():
    os.makedirs(INBOX, mode=0o700, exist_ok=True)
    lock = open(f"{CACHE}/collect.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return log("прошлый проход ещё идёт — пропуск")
    st = load()
    if st.get("flood_until", 0) > time.time():
        return log("пауза FloodWait до", datetime.fromtimestamp(st["flood_until"], MSK))
    try:
        asyncio.run(run(st))
        st["fails"] = 0
    except errors.FloodWaitError as e:
        st["flood_until"] = time.time() + e.seconds + 60
        send(f"⏸ <b>Сбор Telegram на паузе</b>\n\nTelegram попросил подождать {e.seconds // 60 + 1} мин. "
             "Продолжу сам после паузы, ничего делать не нужно.")
        log("FloodWait", e.seconds)
    except Exception as e:
        st["fails"] = st.get("fails", 0) + 1
        log("ошибка", repr(e))
        if st["fails"] == 3:   # одна и та же беда трижды подряд — сообщить один раз
            send(f"⚠️ <b>Сбор Telegram: 3 ошибки подряд</b>\n\n{html.escape(repr(e))[:500]}\n\n"
                 "Разобрать — с Mac: «почини сбор Telegram».")
    save(st)


if __name__ == "__main__":
    main()
