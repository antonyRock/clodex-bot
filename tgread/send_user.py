#!/usr/bin/env python3
"""Сообщения людям с аккаунта владельца. Запускает только бот (bot/tgsend.py): писать — после нажатия кнопки владельцем.

send_user.py find "<кому>"      — кто это: точное имя чата или контакта, @имя, номер чата, «Избранное». Ничего не пишет.
send_user.py list <номер чата>… — запланированные владельцем сообщения в этих чатах. Ничего не пишет.
send_user.py do <id>            — выполнить одно подтверждённое действие: отправить, запланировать, перенести или удалить запланированное.

`do` не принимает ни текста, ни получателя: берёт их из записи бота (tgsend.json) и только в состоянии «sending» — в него запись
переводит нажатие кнопки. Поэтому уходит ровно то, что владелец видел в карточке.
Ответ — одна строка JSON. Поле sent при ошибке: "no" — точно не ушло, "unknown" — связь оборвалась, могло уйти.
Сеанс открывает под замком сборщика; сколько ждать при ограничении Telegram (FloodWait) — сообщает, само не ждёт.
"""
import asyncio, fcntl, hashlib, io, json, os, re, sys, time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

LOCK = "/root/Claude_кэш/tg-live/collect.lock"
STORE = "/root/tg-bot/tgsend.json"
CHATS = "/root/tg-bot/tgsend_chats.json"   # имена чатов и контактов: список целиком Telegram отдаёт редко, иначе просит ждать
CHATS_TTL = 900
LOCK_WAIT = 150        # сборщик держит сеанс недолго; дольше не ждём
SELF = ("избранное", "saved messages", "себе", "мне", "me")
SERVICE = (777000,)    # служебный чат Telegram с кодами входа


class Refuse(Exception):
    """Понятный отказ до отправки."""


def norm(s):
    return re.sub(r"\s+", " ", (s or "").replace("ё", "е").replace("Ё", "Е")).strip().casefold()


LAT = dict(zip("абвгдезийклмнопрстуфхцыьъэ", ["a", "b", "v", "g", "d", "e", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s", "t", "u",
                                             "f", "kh", "ts", "y", "", "", "e"]), ж="zh", ч="ch", ш="sh", щ="sch", ю="yu", я="ya")


def latin(s):
    """«Рустам», «Rustam» и «Rus Tam» — одно имя: люди в Telegram подписаны по-разному."""
    return "".join(LAT.get(c, c) for c in norm(s) if c != " ")


def clean(s):
    """Имя чата в одну строку, без невидимых символов: чужое имя не должно подделывать строки карточки."""
    return re.sub(r"\s+", " ", "".join(c if c.isprintable() else " " for c in s or "")).strip()[:80] or "без имени"


def text_hash(s):
    return hashlib.sha256((s or "").encode()).hexdigest()


def describe(e, me_id):
    """Карточка получателя или отказ: ботам, каналам, служебному чату и удалённым не пишем."""
    from telethon import utils
    from telethon.tl import types
    name = clean(utils.get_display_name(e))
    out = {"peer": utils.get_peer_id(e), "name": name, "username": getattr(e, "username", None) or "", "contact": True}
    if isinstance(e, types.User):
        if e.id == me_id:
            return {**out, "name": "Избранное", "kind": "сам себе"}
        if e.bot:   # сообщение боту — это команда от имени владельца
            raise Refuse(f"«{name}» — бот, ботам с вашего аккаунта не пишу")
        if e.id in SERVICE or e.deleted:
            raise Refuse(f"«{name}» — служебный или удалённый аккаунт")
        return {**out, "kind": "человек", "contact": bool(e.contact)}
    if isinstance(e, types.Channel) and e.broadcast:
        raise Refuse(f"«{name}» — канал, в каналы так не пишу")
    if isinstance(e, (types.Chat, types.Channel)):
        n = getattr(e, "participants_count", None)
        return {**out, "kind": "группа" + (f", участников: {n}" if n else "")}
    raise Refuse("это не человек и не группа")


def pick(name, found):
    """Номер одного получателя по имени. found — [[имя, @имя, номер]]. Сначала точное имя, потом часть, потом то же латиницей;
    неоднозначно — отказ со списком."""
    uniq = list({f[2]: f for f in found}.values())
    hits = []
    for form in (norm, latin):
        want = form(name)
        hits = hits or [f for f in uniq if form(f[0]) == want] or [f for f in uniq if want in form(f[0])]
    if not hits:
        raise Refuse(f"не нашёл в Telegram «{clean(name)}»: нужно имя, как в списке чатов, или @имя")
    if len(hits) > 1:
        rows = "; ".join(f"{clean(f[0])} ({'@' + f[1] if f[1] else f[2]})" for f in hits[:8])
        raise Refuse(f"подходит несколько: {rows}. Уточните, кому")
    return hits[0][2]


async def chats(k, fresh):
    """Имена всех чатов и контактов; недавний список — из файла."""
    from telethon import errors, functions, utils
    try:
        age = time.time() - os.path.getmtime(CHATS)
        if age < (60 if fresh else CHATS_TTL):
            return json.load(open(CHATS, encoding="utf-8")), age < 60
    except (OSError, ValueError):
        pass
    for last in (False, True):
        try:
            out = [[d.name, getattr(d.entity, "username", None), d.id] async for d in k.iter_dialogs(limit=800)
                   if not getattr(d.entity, "migrated_to", None)]   # старая копия группы, ставшей супергруппой
            break
        except errors.FloodWaitError as e:
            if last or e.seconds > 60:
                raise
            await asyncio.sleep(e.seconds + 1)
    out += [[utils.get_display_name(u), u.username, u.id] for u in (await k(functions.contacts.GetContactsRequest(hash=0))).users]
    with os.fdopen(os.open(CHATS, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False)
    return out, True


async def find(k, to):
    from telethon import errors
    me = await k.get_me()
    to = to.strip()
    if norm(to) in SELF:
        return describe(me, me.id)
    m = re.fullmatch(r"(?:https?://)?(?:t\.me/|@)([A-Za-z][A-Za-z0-9_]{3,31})/?", to)
    if m:
        try:
            return describe(await k.get_entity(m.group(1)), me.id)
        except (ValueError, errors.UsernameNotOccupiedError, errors.UsernameInvalidError):
            raise Refuse(f"в Telegram нет @{m.group(1)}")
    if len(norm(to)) < 2:
        raise Refuse("не указано, кому")
    found, fresh = await chats(k, False)
    if re.fullmatch(r"-?\d{4,}", to):
        peer = next((f[2] for f in found if f[2] == int(to)), None)
        if peer is None:
            raise Refuse(f"среди ваших чатов нет чата с номером {to}")
    else:
        try:
            peer = pick(to, found)
        except Refuse:
            if fresh:
                raise
            peer = pick(to, (await chats(k, True))[0])   # чат мог появиться только что
    return describe(await k.get_entity(peer), me.id)


async def chat_of(k, peer):
    return "me" if int(peer) == (await k.get_me()).id else await k.get_input_entity(int(peer))


def row(m):
    return {"id": m.id, "text": m.message or "", "at": m.date.isoformat(), "media": bool(m.media),
            "file": (m.file.name or "") if m.file else ""}


async def listing(k, peers):
    out = []
    for p in peers:
        e = await chat_of(k, p)
        for m in [m async for m in k.iter_messages(e, scheduled=True)]:
            out.append({**row(m), "peer": int(p)})
    return {"items": sorted(out, key=lambda x: x["at"])}


def load_file(path, sha):
    """Файл читается один раз: проверили и отправили одни и те же байты."""
    data = open(path, "rb").read()
    if hashlib.sha256(data).hexdigest() != sha:
        raise Refuse("файл изменился после показа карточки")
    f = io.BytesIO(data)
    f.name = os.path.basename(path)
    return f


async def act(k, d, started):
    """started() — отметить, что запрос на запись ушёл: ошибка связи после этого не значит «не отправлено»."""
    from telethon import functions
    when = datetime.fromisoformat(d["when"]) if d.get("when") else None
    if when and when.timestamp() < time.time() + 30:   # Telegram отправил бы сразу
        raise Refuse("назначенное время уже прошло")
    e = await k.get_input_entity(await chat_of(k, d["peer"]))
    if d["action"] == "send":
        f = load_file(d["file"], d["file_sha"]) if d.get("file") else None
        started()
        m = await k.send_message(e, d["text"], parse_mode=None, file=f, schedule=when)
        return {"msg": m.id}
    old = [m async for m in k.iter_messages(e, scheduled=True) if m.id == d["msg"]]
    if not old:
        raise Refuse("этого сообщения уже нет среди запланированных: ушло или удалено")
    if text_hash(old[0].message) != d["old_sha"] or old[0].date.isoformat() != d["old_at"]:
        raise Refuse("запланированное сообщение изменилось после показа карточки")
    started()
    if d["action"] == "move":
        await k(functions.messages.EditMessageRequest(peer=e, id=d["msg"], schedule_date=when))
    elif d["action"] == "drop":
        await k(functions.messages.DeleteScheduledMessagesRequest(peer=e, id=[d["msg"]]))
    else:
        raise Refuse("неизвестное действие")
    return {"msg": d["msg"]}


def record(did):
    d = json.load(open(STORE, encoding="utf-8")).get(did)
    if not d or d.get("status") != "sending":
        raise Refuse("нет подтверждения кнопкой")
    return d


async def session(job):
    from tg_common import client
    k = client()
    await k.connect()
    try:
        if not await k.is_user_authorized():
            raise Refuse("сеанс Telegram не авторизован, нужен повторный вход")
        return await job(k)
    finally:
        await k.disconnect()


def locked(job):
    with open(LOCK, "w") as lk:
        end = time.time() + LOCK_WAIT
        while True:
            try:
                fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.time() > end:
                    raise Refuse("Telegram занят сбором чатов, попробуйте через пару минут")
                time.sleep(1)
        return asyncio.run(session(job))


def failure(e, started):
    """Что сказать об ошибке и ушло ли сообщение. Отказ Telegram (кроме сбоев на его стороне) — точно не ушло."""
    from telethon import errors
    if isinstance(e, Refuse):
        return {"ok": False, "error": str(e), "sent": "no"}
    if isinstance(e, errors.FloodWaitError):
        return {"ok": False, "error": f"Telegram просит подождать {e.seconds} с", "sent": "no"}
    refused = isinstance(e, errors.RPCError) and 0 < abs(e.code or 0) < 500
    return {"ok": False, "error": f"{type(e).__name__}: {e}"[:300], "sent": "unknown" if started and not refused else "no"}


def main(argv):
    flag = []
    try:
        cmd, args = argv[0], argv[1:]
        if cmd == "find":
            res = locked(lambda k: find(k, args[0]))
        elif cmd == "list":
            res = locked(lambda k: listing(k, args))
        elif cmd == "do":
            d = record(args[0])
            res = locked(lambda k: act(k, d, lambda: flag.append(1)))
        else:
            raise Refuse("неизвестная команда")
        return {"ok": True, **res}
    except Exception as e:
        return failure(e, bool(flag))


if __name__ == "__main__":
    print(json.dumps(main(sys.argv[1:]), ensure_ascii=False))
