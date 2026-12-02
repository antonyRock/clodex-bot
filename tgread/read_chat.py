"""Прочитать последние сообщения одного чата Telegram владельца — по просьбе в боте («прочитай чат с …»).

Только чтение: отметок о прочтении не ставит, писать от имени владельца не умеет.
Сеанс тот же, что у сборщика, — через его блокировку collect.lock (два потока одного сеанса Telegram может сбросить).
Сохраняет прочитанное без дублей в кэш /root/Claude_кэш/tg-live/chats/<имя чата>.txt — чтобы база обрастала и бот потом мог ответить по нему.
Запуск: /root/tg-reader/venv/bin/python /root/tg-reader/read_chat.py "<имя чата>" [N, по умолчанию 40, не больше 300]
"""
import asyncio
import fcntl
import pathlib
import re
import sys

sys.path.insert(0, "/root/tg-reader")
from tg_common import client  # noqa: E402

CACHE = "/root/Claude_кэш/tg-live"
OUT = pathlib.Path(CACHE) / "chats"


async def main(name, n):
    k = client()
    await k.connect()
    try:
        if not await k.is_user_authorized():
            print("сеанс Telegram не авторизован — нужен повторный вход")
            return 2
        target = None
        dialogs = [d async for d in k.iter_dialogs(limit=800)]
        for d in dialogs:                                # сначала точное имя, потом часть имени
            if d.name.strip().lower() == name.lower():
                target = d
                break
        if not target:
            hits = [d for d in dialogs if name.lower() in d.name.lower()]
            if len(hits) > 1:
                print("нашлось несколько чатов, уточни имя:", "; ".join(d.name for d in hits[:10]))
                return 1
            target = hits[0] if hits else None
        if not target:
            print("чат не найден:", name)
            return 1
        msgs = [m async for m in k.iter_messages(target, limit=n)]
        out = []
        for m in reversed(msgs):
            if m.out:
                who = "Владелец"
            else:
                s = m.sender
                who = (" ".join(x for x in [getattr(s, "first_name", None), getattr(s, "last_name", None)] if x)
                       or getattr(s, "title", None) or target.name) if s else target.name
            t = (m.message or "").replace("\n", " / ") or "[медиа/стикер]"
            if m.reply_to and getattr(m.reply_to, "reply_to_msg_id", None):
                t = "[ответ] " + t
            out.append(f"{m.date.astimezone().strftime('%Y-%m-%d %H:%M')} | #{m.id} | {who}: {t}")
        print("#", target.name)
        for line in out:
            print(line[:3000])
        OUT.mkdir(parents=True, exist_ok=True)
        f = OUT / (re.sub(r'[\\/:*?"<>|]+', "_", target.name.strip()) + ".txt")
        old = f.read_text().splitlines() if f.exists() else [f"# {target.name} (id {target.id})"]
        body = set(old[1:])
        new = [x for x in out if x not in body]
        body.update(new)
        key = lambda x: (x[:16], int(x.split("#", 1)[1].split(" ", 1)[0]) if " | #" in x else 0)
        f.write_text("\n".join([old[0]] + sorted(body, key=key)) + "\n")
        print(f"-- сохранено: {f} (+{len(new)} новых, всего {len(body)})")
        return 0
    finally:
        await k.disconnect()


if __name__ == "__main__":
    if len(sys.argv) < 2 or not sys.argv[1].strip():
        print('нужно имя чата: read_chat.py "<имя>" [N]')
        sys.exit(1)
    n = max(1, min(int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2].isdigit() else 40, 300))
    lock = open(f"{CACHE}/collect.lock", "w")
    fcntl.flock(lock, fcntl.LOCK_EX)                  # ждём, пока сборщик закончит
    sys.exit(asyncio.run(main(sys.argv[1].strip(), n)))
