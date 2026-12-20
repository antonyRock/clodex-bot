"""Склейка сообщений, пришедших подряд (решение владельца 2026-12-20).

Telegram присылает «ответ + свой текст», «пересылка + комментарий», «фото + подпись отдельно» несколькими
сообщениями — агент отвечал на каждое. Теперь части одного чата и темы копятся, пока не наступит тишина
WAIT секунд, и уходят агенту одним запросом. Пока бот занят разбором входящего (распознаёт голосовое,
скачивает файл), тишина не наступает: следующее сообщение успеет присоединиться.
"""
import threading
import time

WAIT = 3.0          # секунд тишины после последнего сообщения
HEAD = ("[Несколько сообщений подряд — это один запрос (например, ответ на сообщение + пересланное, "
        "или фото + текст). Ответь один раз на всё вместе.]")

_lock = threading.Lock()
_pend = {}          # (chat, thread) -> {"parts": [(order, prompt)], "target": ..., "last": t}
_busy = 0           # сколько входящих сейчас разбирается
_last_busy = 0.0    # когда закончили разбирать последнее


def add(chat, thread, prompt, target=None, order=0):
    """Положить часть запроса. order — номер сообщения в Telegram: части идут в порядке отправки,
    даже если альбом или голосовое разобрались позже текста."""
    now = time.time()
    with _lock:
        p = _pend.setdefault((chat, thread), {"parts": [], "target": None, "last": now})
        p["parts"].append((order, prompt))
        p["target"] = p["target"] or target
        p["last"] = now


class handling:
    """with batch.handling(): … — пока разбираем входящее, склейку не отправлять."""
    def __enter__(self):
        global _busy
        with _lock:
            _busy += 1

    def __exit__(self, *a):
        global _busy, _last_busy
        with _lock:
            _busy -= 1
            _last_busy = time.time()


def merge(parts):
    texts = [p for _, p in sorted(parts, key=lambda x: x[0])]
    return texts[0] if len(texts) == 1 else HEAD + "\n\n" + "\n\n— — —\n\n".join(texts)


def ready(now=None, hold=()):
    """Готовые запросы: [(chat, thread, prompt, target)], убирает их из очереди. hold — (chat, thread), которые
    ещё ждут (собирается альбом)."""
    now = now or time.time()
    out = []
    with _lock:
        if _busy or now - _last_busy < WAIT:
            return out
        for k in [k for k, p in _pend.items() if now - p["last"] >= WAIT and k not in hold]:
            p = _pend.pop(k)
            out.append((k[0], k[1], merge(p["parts"]), p["target"]))
    return out
