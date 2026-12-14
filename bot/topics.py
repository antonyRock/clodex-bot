"""Темы в личном чате с ботом (Bot API 9.3+): разговор по проекту или поездке — в своей теме, у каждой темы своя сессия агента.

Как устроено:
- режим тем включает владелец командой /topics on (setMySettings has_topics_enabled), выключает /topics off — откат к одному чату;
- поток, который обрабатывает сообщение, помнит номер темы (CTX); api() бота сам дописывает message_thread_id к отправке,
  а ключи состояния (сессия агента, выбранный агент, черновик письма) берутся через key() — у темы свои;
- без тем (номер темы пуст) всё работает как раньше: ключи те же, что до тем.
- тему создаёт бот (агент пишет строку «TOPIC: Название») или владелец («создай тему …», или сам в Telegram);
- тема без сообщений IDLE_DAYS дней → бот спрашивает в ней «Убрать» / «Оставить». В личном чате Telegram тему можно только
  удалить (closeForumTopic — только для групп), поэтому «Убрать» удаляет тему; переписка остаётся в журнале чата;
- непрочитанное: прочитал ли владелец ответ, Telegram боту не сообщает. Поэтому бот ставит теме значок UNREAD_EMOJI, когда ответил,
  и возвращает прежний, когда владелец написал в теме или нажал в ней любую кнопку (есть отдельная «✓ Прочитано»);
- название: «переименуй тему в …» (в теме) или «переименуй тему A в B» (откуда угодно); тему, которую Telegram назвал сам
  по первым словам, переименовывает агент строкой «TOPIC_RENAME: Название»;
- порядок тем бот менять не может (в Bot API нет метода) — владелец закрепляет темы сам в Telegram.
"""
import json
import os
import re
import threading
import time

BASE = "/root/tg-bot"
FILE = f"{BASE}/topics.json"
IDLE_DAYS = 14
SEND_METHODS = {"sendMessage", "sendRichMessage", "sendDocument", "sendPhoto", "sendChatAction", "sendVoice",
                "sendAudio", "sendVideo", "sendMediaGroup", "sendLocation", "sendContact", "sendSticker", "sendAnimation"}
SERVICE = ("forum_topic_created", "forum_topic_edited", "forum_topic_closed", "forum_topic_reopened",
           "general_forum_topic_hidden", "general_forum_topic_unhidden")
CREATE_RE = re.compile(r"^\s*(?:создай|заведи|открой|сделай)\s+(?:новую\s+|отдельную\s+)?тему(?:\s+(?:про|по|для)\s+|\s*:\s*|\s+)[«\"]?(.+?)[»\"]?[.!]?\s*$", re.I)
TOPIC_LINE = re.compile(r"^TOPIC:[ \t]*(.+?)[ \t]*$", re.M)
RENAME_LINE = re.compile(r"^TOPIC_RENAME:[ \t]*(.+?)[ \t]*$", re.M)
RENAME_RE = re.compile(r"^\s*(?:переименуй|переименовать|назови)\s+(?:эту\s+|текущую\s+)?тему\s*:?\s+(.+?)\s*$", re.I)
UNREAD_EMOJI = "❗️"   # из набора getForumTopicIconStickers: обычному боту другие значки для тем недоступны (красного круга там нет)
AUTO_LEN = 16        # Telegram обрезает автоматическое название до 16 знаков

CTX = threading.local()
_lock = threading.Lock()


def cur():
    return getattr(CTX, "thread", None)


def set_cur(thread):
    CTX.thread = int(thread) if thread else None


def key(chat):
    """Ключ состояния: без темы — как раньше (номер чата), в теме — свой."""
    t = cur()
    return str(chat) if not t else f"{chat}_t{t}"


def thread_of(msg):
    """Номер темы входящего сообщения или None (основной чат)."""
    return msg.get("message_thread_id") if msg.get("is_topic_message") else None


def is_service(msg):
    return any(k in msg for k in SERVICE)


def load():
    try:
        return json.load(open(FILE))
    except Exception:
        return {}


def save(d):
    tmp = FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, FILE)


def touch(chat, thread, name=None, by=None):
    """Отметить активность в теме; неизвестную тему (создана в Telegram вручную) — завести."""
    if not thread:
        return
    with _lock:
        d = load()
        t = d.setdefault(str(thread), {"chat": chat, "name": name or f"Тема {thread}", "created": time.time(), "by": by or "владелец"})
        if name:
            t["name"] = name
        t["last"] = time.time()
        t.pop("asked", None)
        save(d)


def name(thread):
    return (load().get(str(thread)) or {}).get("name") or f"Тема {thread}"


def find(chat, title):
    """Тема с тем же названием (без учёта регистра) → номер или None."""
    norm = title.strip().lower()
    for k, v in load().items():
        if v.get("chat") == chat and v.get("name", "").strip().lower() == norm and not v.get("removed"):
            return int(k)
    return None


def clean(title):
    return re.sub(r"\s+", " ", title or "").strip(" .!«»\"'")[:60]


def parse_rename(text, chat):
    """«переименуй тему в X» → (None, X) — текущая тема; «переименуй тему A в B» → (номер A, B). Не команда → None.
    В названиях бывает своё « в » («Поездка в Китай»), поэтому A ищется среди известных тем."""
    m = RENAME_RE.match(text) if len(text) <= 160 and "\n" not in text else None
    if not m:
        return None
    rest = m.group(1)
    for sep in re.finditer(r"\s+(?:в|на)\s+", rest, re.I):
        old = find(chat, clean(rest[:sep.start()]))
        if old:
            return old, clean(rest[sep.end():])
    return None, clean(re.sub(r"^(?:в|на|как)\s+", "", rest, flags=re.I))


def auto_named(t):
    """Название дал не человек: Telegram пометил его сам (is_name_implicit) или, у старых записей, это обрезок первых слов."""
    if "implicit" in t:
        return bool(t["implicit"])
    n = t.get("name", "")
    return t.get("by") != "агент" and (len(n) >= AUTO_LEN - 1 and len(n) <= AUTO_LEN or n == "New Thread" or n.startswith("/"))


def alive(chat=None):
    return {int(k): v for k, v in load().items() if not v.get("removed") and (chat is None or v.get("chat") == chat)}


def idle(now=None):
    """Темы без сообщений IDLE_DAYS дней, о которых ещё не спрашивали: [(чат, тема, название)]."""
    now = now or time.time()
    out = []
    for k, v in load().items():
        if v.get("removed") or v.get("asked"):
            continue
        if now - v.get("last", v.get("created", now)) >= IDLE_DAYS * 86400:
            out.append((v["chat"], int(k), v.get("name", k)))
    return out


def mark(thread, **kw):
    with _lock:
        d = load()
        if str(thread) in d:
            d[str(thread)].update(kw)
            save(d)


def prompt_prefix(thread):
    hint = ("Название темы Telegram составил сам из первых слов — по нему тему не найти. Когда станет ясно, о чём разговор, добавь в конец "
            "ответа отдельную строку «TOPIC_RENAME: Короткое название» (до 40 знаков; проект — как в реестре проектов, поездка — «Поездка в …»).") \
        if auto_named(load().get(str(thread)) or {}) else ""
    return (f"[Тема Telegram «{name(thread)}». Это отдельный разговор по этой теме, со своей сессией. "
            "Если владелец пишет о другом проекте — ответь коротко и предложи перейти в его тему. " + hint + "]\n")


SYSTEM_NOTE = (
    "Темы Telegram: в личном чате с ботом бывают темы (проект, поездка), у каждой своя сессия агента; в начале сообщения из темы "
    "бот пишет её название. Если в основном чате владелец начал разговор о новом проекте или поездке, к которому будет возвращаться, "
    "заведи тему: добавь в конец ответа отдельную строку «TOPIC: Короткое название» (до 40 знаков; проект — как в реестре проектов, "
    "поездка — «Поездка в …»). Бот создаст тему (или найдёт такую же) и пришлёт ссылку. Для разового вопроса тему не заводи; "
    "внутри темы новую тему не заводи. Владелец просит переименовать тему, в которой пишет, — отдельная строка «TOPIC_RENAME: Новое название». "
    "Порядок тем бот менять не может: владелец закрепляет нужные сам в списке тем Telegram. "
)
