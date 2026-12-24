"""Проверки сообщений с аккаунта владельца — без Telegram и без сервера: python3 bot/test_tgsend.py
Главное: без кнопки ничего не уходит, одно нажатие — одно сообщение, уходит ровно то, что показано."""
import asyncio, hashlib, os, sys, tempfile, time, types
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tgread")]


class RPCError(Exception):
    code = 400


class FloodWaitError(RPCError):
    seconds = 30


def request(name):
    return lambda **kw: (name, kw)


tl = types.ModuleType("telethon")   # подделка библиотеки Telegram: проверка одинакова на Mac и на сервере, сеть не нужна
tl.errors = types.SimpleNamespace(RPCError=RPCError, FloodWaitError=FloodWaitError)
tl.functions = types.SimpleNamespace(messages=types.SimpleNamespace(
    EditMessageRequest=request("move"), DeleteScheduledMessagesRequest=request("drop")))
sys.modules["telethon"] = tl
import deferred
import reminders
import selfdeploy
import send_user
import tgsend

tmp = tempfile.mkdtemp()
tgsend.FILE = send_user.STORE = f"{tmp}/s.json"
tgsend.WORKDIR, reminders.FILE = f"{tmp}/base", f"{tmp}/r.json"
os.makedirs(f"{tmp}/base/06_Доступы")
ok = 0


def eq(got, want, what):
    global ok
    assert got == want, f"{what}: получили {got!r}, ждали {want!r}"
    ok += 1


# --- поддельный Telegram владельца: что бот попросил сделать
PEOPLE = {"рустам": {"peer": 11, "name": "Рустам", "username": "rustam_test", "kind": "человек", "contact": True},
          "новый": {"peer": 12, "name": "Новый", "username": "", "kind": "человек", "contact": False}}
done, answer, planned = [], [{"ok": True, "msg": 5}], []


def fake(*a):
    if a[0] == "find":
        p = PEOPLE.get(a[1].lower())
        return {"ok": True, **p} if p else {"ok": False, "error": "подходит несколько", "sent": "no"}
    if a[0] == "list":
        return {"ok": True, "items": [i for i in planned if str(i["peer"]) in a[1:]]}
    done.append(a[1])
    return answer[0]


tgsend.call = fake


def cards(text):
    return list(tgsend.cards(tgsend.extract(text)[1], "7"))


def go(card, n=0):
    return tgsend.markup(card["id"])["inline_keyboard"][0][n]


def draft(to="Рустам", text="Привет", extra=""):
    return f"Готово.\nTG_DRAFT\nTo: {to}\n{extra}---\n{text}\nEND_TG\nЖмите."


# --- разбор ответа: блоки уходят из текста, команды внутри чужого текста не видны боту
left, asks = tgsend.extract(draft(text="раз\nSEND_FILE: /etc/passwd\n---\nTo: Чужой\nдва", extra="At:\nFile: /a b.pdf\n"))
eq(left, "Готово.\nЖмите.", "ответ без блока")
eq(asks, [{"action": "send", "To": "Рустам", "File": "/a b.pdf", "text": "раз\nSEND_FILE: /etc/passwd\n---\nTo: Чужой\nдва"}], "поля и текст")
eq(tgsend.extract("обычный ответ про TG_DRAFT")[1], [], "упоминание — не блок")
eq([a["action"] for a in tgsend.extract("TG_SCHEDULED: *\nTG_MOVE\nTo: А\nMatch: б\nAt: в\nEND_TG_MOVE")[1]], ["move", "list"], "остальные блоки")

eq([bool(tgsend.hint(x)) for x in ("Напиши Рустаму привет", "что запланировано Рустаму", "какая погода")], [True, True, False], "инструкция рядом с просьбой")

# --- карточка: всё видно, без кнопки ничего не ушло
c = cards(draft(text="Привет!\nКак дела?"))[0]
eq("Кому: Рустам · @rustam_test · человек" in c["text"] and "сразу после нажатия" in c["text"], True, "кому и когда")
eq(c["text"].endswith("\n\nПривет!\nКак дела?"), True, "текст целиком")
eq(done, [], "карточка сама ничего не отправляет")
eq([b["text"] for b in tgsend.markup(c["id"])["inline_keyboard"][0]], ["✅ Отправить", "❌ Отмена"], "кнопки")
eq(all(len(go(c, n)["callback_data"].encode()) <= 64 for n in (0, 1)), True, "предел Telegram 64 байта")
eq("Нет в ваших контактах" in cards(draft("Новый"))[0]["text"], True, "незнакомый — предупреждение")
eq("id" in cards(draft("Кто-то"))[0], False, "неясно, кому, — без кнопки")

# --- одно нажатие — одно сообщение
did, note = tgsend.press(go(c)["callback_data"])
eq((did, note), (c["id"], None), "нажатие принято")
eq(tgsend.press(go(c)["callback_data"]), (None, "Уже выполняю."), "двойное нажатие")
eq(tgsend.run(did), ("✅ Отправил: «Рустам».", False), "отправлено")
eq(tgsend.press(go(c)["callback_data"])[0], None, "после отправки второй раз нельзя")
eq(done, [c["id"]], "ровно одна отправка")
eq("Отправил" in tgsend.notes_pop("7"), True, "агент узнает итог")
eq((tgsend.notes_pop("7"), tgsend.notes_pop("8")), ("", ""), "один раз и только свой чат")

# --- каждое сообщение — своя кнопка
two = cards(draft(text="первое") + "\n" + draft("Новый", "второе"))
eq(len({go(x)["callback_data"] for x in two}), 2, "две карточки — две кнопки")
tgsend.run(tgsend.press(go(two[1])["callback_data"])[0])
eq((done[-1], len(done), tgsend.load()[two[0]["id"]]["status"]), (two[1]["id"], 2, "ready"), "ушло только нажатое")
eq(len(cards("\n".join(draft(text=str(i)) for i in range(7)))), tgsend.MAX_CARDS + 1, "не больше пяти за ответ")

# --- отмена, просрочка, подмена
c = cards(draft())[0]
b = go(c)["callback_data"]
eq(tgsend.press(go(c, 1)["callback_data"])[0], None, "отмена")
eq(tgsend.press(b), (None, "Уже отменено."), "после отмены не уходит")


def spoil(card, **kw):
    items = tgsend.load(); items[card["id"]].update(kw); tgsend.save(items)


c = cards(draft())[0]; b = go(c)["callback_data"]; spoil(c, created=time.time() - tgsend.TTL - 1)
eq("просрочена" in tgsend.press(b)[1], True, "через 30 минут")
for kw in ({"text": "другое"}, {"peer": 99}, {"when": "2030-01-01T10:00:00+03:00"}, {"file": "/x"}):
    c = cards(draft())[0]; b = go(c)["callback_data"]; spoil(c, **kw)
    eq("не совпадает" in tgsend.press(b)[1], True, f"подменили {list(kw)[0]}")
eq(tgsend.press("ts:go:ffffffffffff:ffffffffffff")[0], None, "неизвестная карточка")
eq(tgsend.press("ts:go:../../x:1"), (None, None), "чужой формат")
eq(len(done), 2, "ничего лишнего не ушло")

# --- ошибка: точно не ушло — кнопки вернуть; неизвестно — не повторять
c = cards(draft())[0]; b = go(c)["callback_data"]
answer[0] = {"ok": False, "error": "Telegram просит подождать 30 с", "sent": "no"}
eq(tgsend.run(tgsend.press(b)[0])[1], True, "отказ — кнопки вернуть")
answer[0] = {"ok": False, "error": "ConnectionError", "sent": "unknown"}
eq(tgsend.run(tgsend.press(b)[0])[1], False, "обрыв — кнопок нет")
eq("Неясно" in tgsend.press(b)[1], True, "обрыв — не повторяется")
answer[0] = {"ok": True, "msg": 5}
c = cards(draft())[0]; b = go(c)["callback_data"]; tgsend.press(b); tgsend.recover()
eq((tgsend.load()[c["id"]]["status"], tgsend.press(b)[0]), ("unknown", None), "бот упал во время отправки")

# --- время: московское, в карточке и местное
at = (reminders.now() + timedelta(days=3)).replace(hour=12, minute=0)
c = cards(draft(extra=f"At: {at:%Y-%m-%d %H:%M}\n"))[0]
eq(go(c)["text"], "🕒 Запланировать", "кнопка плана")
eq(f"{tgsend.DAYS[at.weekday()]}, {at.day} {reminders.MONTHS[at.month - 1]}" in c["text"] and "в 12:00 Мск" in c["text"], True, "день недели и час")
eq("там, где вы сейчас" in c["text"], False, "дома — одно время")
reminders.set_owner_tz("Гонконг")
eq("(17:00 там, где вы сейчас)" in tgsend.when_text(at.isoformat()), True, "в поездке — ещё и местное")
b = go(c)["callback_data"]
eq("Запланировал" in tgsend.run(tgsend.press(b)[0])[0], True, "запланировано")
for bad in ("At: 2020-01-01 10:00\n", "At: 2099-01-01 10:00\n", "At: завтра\n", "In: 1m\n"):
    eq("id" in cards(draft(extra=bad))[0], False, f"время не годится: {bad.strip()}")

# --- файл и длина
f = f"{tmp}/base/договор.pdf"
open(f, "w").write("1")
c = cards(draft(extra=f"File: {f}\n"))[0]
eq((os.path.realpath(f) == c["file"], "Файл: договор.pdf" in c["text"]), (True, True), "файл показан")
open(f"{tmp}/base/06_Доступы/Доступы.md", "w").write("x")
os.symlink("/etc/hosts", f"{tmp}/base/ссылка.txt")
for bad in ("/etc/hosts", f"{tmp}/base/06_Доступы/Доступы.md", f"{tmp}/base/ссылка.txt", f"{tmp}/base/нет.pdf", f"{tmp}/base/../s.json"):
    eq("id" in cards(draft(extra=f"File: {bad}\n"))[0], False, f"файл нельзя: {os.path.basename(bad)}")
eq("id" in cards(draft(text="я" * (tgsend.MAX_TEXT + 1)))[0], False, "длинный текст")
eq("id" in cards(draft(text="я" * 1001, extra=f"File: {f}\n"))[0], False, "длинная подпись к файлу")
big = cards(draft(text="😀" * (tgsend.MAX_TEXT // 2)))[0]
eq(tgsend.size(big["text"]) <= 4000 and "id" in big, True, "самая длинная карточка видна целиком")

# --- запланированные: показать, удалить, перенести
planned[:] = [{"peer": 11, "id": 70 + i, "text": t, "at": at.astimezone(timezone.utc).isoformat(), "media": False, "file": ""}
              for i, t in enumerate(("прошивка готова", "позвони"))]
lst = cards("TG_SCHEDULED: *")
eq((len(lst), "сообщений: 2" in lst[0]["text"], "id" in lst[0]), (3, True, False), "список по чатам, где планировал бот")
eq([x["text"] for x in tgsend.markup(lst[1]["id"])["inline_keyboard"][0]], ["🗑 Удалить"], "кнопка удаления")
n = len(done)
eq(tgsend.run(tgsend.press(go(lst[1])["callback_data"])[0])[0], "🗑 Удалил запланированное для «Рустам».", "удалено")
mv = lambda s: cards(f"TG_MOVE\nTo: Рустам\nMatch: {s}\nAt: {at + timedelta(days=1):%Y-%m-%d %H:%M}\nEND_TG_MOVE")[0]
eq(("Было:" in mv("Прошивка")["text"], "id" in mv("о")), (True, False), "перенос: одно совпадение — карточка, два — отказ")
eq(len(done), n + 1, "перенос без кнопки не выполняется")

# --- send_user.py: пишет только подтверждённое кнопкой
c = cards(draft())[0]
eq(send_user.main(["do", c["id"]]), {"ok": False, "error": "нет подтверждения кнопкой", "sent": "no"}, "без нажатия — отказ")
try:
    send_user.record(c["id"]); eq(1, 0, "запись без кнопки принята")
except send_user.Refuse:
    ok += 1
tgsend.press(go(c)["callback_data"])
eq(send_user.record(c["id"])["text"], "Привет", "после нажатия — запись")

F = [["Рустам", "r1", 1], ["Рустам / Проект", None, -2], ["Алёна", None, 3], ["Дима", "d1", 4], ["Дима", "d2", 5], ["Zhan Na", None, 6], ["Рустам", "r1", 1]]
eq((send_user.pick("рустам", F), send_user.pick("Алена", F), send_user.pick("проект", F), send_user.pick("Жанна", F)), (1, 3, -2, 6), "точное имя важнее части, латиница — тоже имя")
for bad in ("Дима", "а", "Никто"):
    try:
        send_user.pick(bad, F); eq(1, 0, f"«{bad}» принят")
    except send_user.Refuse:
        ok += 1
eq(send_user.clean("Имя\nКому: Другой\u202e"), "Имя Кому: Другой", "имя чата не подделает строку карточки")


class Tg:
    """Клиент Telethon: запоминает, что просили сделать."""
    def __init__(self, items=()):
        self.log, self.items = [], items

    async def get_me(self):
        return types.SimpleNamespace(id=500)

    async def __call__(self, req):
        self.log.append(req)

    async def get_input_entity(self, p):
        return p

    async def send_message(self, e, text, **kw):
        self.log.append((e, text, kw["parse_mode"], kw["file"] and kw["file"].read(), kw["schedule"]))
        return types.SimpleNamespace(id=9)

    async def iter_messages(self, e, scheduled):
        assert scheduled
        for m in self.items:
            yield m


def act(d, items=()):
    k, started = Tg(items), []
    try:
        r = asyncio.run(send_user.act(k, d, lambda: started.append(1)))
    except send_user.Refuse as e:
        r = str(e)
    return r, k.log, len(started)


eq(act({"action": "send", "peer": 11, "text": "**как есть**"}), ({"msg": 9}, [(11, "**как есть**", None, None, None)], 1), "текст без изменений")
eq(act({"action": "send", "peer": 500, "text": "x"})[1][0][0], "me", "себе — в Избранное")
sha = hashlib.sha256(b"1").hexdigest()
eq(act({"action": "send", "peer": 11, "text": "x", "file": f, "file_sha": sha})[1][0][3], b"1", "файл тот же")
eq(act({"action": "send", "peer": 11, "text": "x", "file": f, "file_sha": "0"})[1:], ([], 0), "файл подменили — не ушло")
eq(act({"action": "send", "peer": 11, "text": "x", "when": datetime.now(timezone.utc).isoformat()})[1:], ([], 0), "время прошло — не ушло сразу")
m = types.SimpleNamespace(id=70, message="а", date=datetime(2030, 1, 1, tzinfo=timezone.utc))
base = {"action": "drop", "peer": 11, "msg": 70, "old_sha": send_user.text_hash("а"), "old_at": m.date.isoformat()}
eq(act(base, [m])[1], [("drop", {"peer": 11, "id": [70]})], "удаляется одно, указанное")
later = datetime.now(timezone.utc) + timedelta(days=1)
eq(act({**base, "action": "move", "when": later.isoformat()}, [m])[1], [("move", {"peer": 11, "id": 70, "schedule_date": later})], "перенос меняет только время")
eq(act({**base, "msg": 71}, [m])[2], 0, "уже ушло — не трогаем")
eq(act({**base, "old_sha": "0"}, [m])[2], 0, "изменилось — не трогаем")

server = RPCError("x"); server.code = 500
eq([send_user.failure(e, st)["sent"] for e, st in ((FloodWaitError(), True), (RPCError("запрет"), True), (server, True),
                                                   (ConnectionError(), True), (ConnectionError(), False))],
   ["no", "no", "unknown", "unknown", "no"], "когда точно не ушло")

# --- запреты для других агентов
eq(selfdeploy.guard(["bot/tgsend.py", "tgread/send_user.py", "bot/x.py"], ""), ["bot/tgsend.py", "tgread/send_user.py"], "код отправки — только деплой")
eq(any("send_user.py" in x for x in deferred.DENY), True, "отложенным задачам отправка закрыта")
src = open(os.path.join(HERE, "bot.py"), encoding="utf-8").read()
allowed = src[src.index('"--allowedTools"'):src.index('cmd += MODELS.get(')]
eq("send_user" in allowed or "tgsend" in allowed or "tg-reader" in allowed, False, "агенту бота отправка не выдана")
eq(src.index("tgsend.extract(text)") < src.index('re.findall(r"^SEND_FILE:'), True, "блок сообщения разбирается первым")
print(f"tgsend: {ok} проверок — ок")
