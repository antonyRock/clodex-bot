"""Темы в личном чате с ботом (Bot API 9.3+): разговор по проекту или поездке — в своей теме, у каждой темы своя сессия агента.

Как устроено:
- режим тем включает владелец командой /topics on (setMySettings has_topics_enabled), выключает /topics off — откат к одному чату;
- поток, который обрабатывает сообщение, помнит номер темы (CTX); api() бота сам дописывает message_thread_id к отправке,
  а ключи состояния (сессия агента, выбранный агент, черновик письма) берутся через key() — у темы свои;
- без тем (номер темы пуст) всё работает как раньше: ключи те же, что до тем.
- тему создаёт бот (агент пишет строку «TOPIC: Название») или владелец («создай тему …», или сам в Telegram);
- тема без сообщений IDLE_DAYS дней → бот спрашивает в ней «Убрать» / «Оставить». В личном чате Telegram тему можно только
  удалить (closeForumTopic — только для групп), поэтому «Убрать» удаляет тему; переписка остаётся в журнале чата.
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
    return (f"[Тема Telegram «{name(thread)}». Это отдельный разговор по этой теме, со своей сессией. "
            "Если владелец пишет о другом проекте — ответь коротко и предложи перейти в его тему.]\n")


SYSTEM_NOTE = (
    "Темы Telegram: в личном чате с ботом бывают темы (проект, поездка), у каждой своя сессия агента; в начале сообщения из темы "
    "бот пишет её название. Если в основном чате владелец начал разговор о новом проекте или поездке, к которому будет возвращаться, "
    "заведи тему: добавь в конец ответа отдельную строку «TOPIC: Короткое название» (до 40 знаков; проект — как в реестре проектов, "
    "поездка — «Поездка в …»). Бот создаст тему (или найдёт такую же) и пришлёт ссылку. Для разового вопроса тему не заводи; "
    "внутри темы новую тему не заводи. "
)
