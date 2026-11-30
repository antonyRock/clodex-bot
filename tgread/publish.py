#!/usr/bin/env python3
"""Опубликовать черновик в канал владельца (__TG_КАНАЛ__). Запускает только бот — по кнопке «Опубликовать» владельца.

publish.py <id>   — печатает JSON {"ok": true, "link": "..."} или {"ok": false, "error": "..."}.
Публикует ровно тот текст, что владелец видел в черновике (drafts/<id>.json), без разметки; повторное нажатие не публикует второй раз.
Сеанс открывает под замком сборщика. Опубликованное — в журнал постов в базе (черновик и что ушло), чтобы агент учился стилю.
"""
import asyncio, fcntl, json, os, sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

CHANNEL = "__TG_КАНАЛ__"
CACHE = "/root/Claude_кэш/tg-live"
LOCK = f"{CACHE}/collect.lock"
POSTS_LOG = "__WORKDIR__/02_Глубокий контекст/11_Стиль_речи_и_письма/05_Черновик и отправлено/Канал — посты {ym}.md"


async def _send(text):
    from tg_common import client
    k = client()
    await k.connect()
    try:
        e = await k.get_entity(CHANNEL)
        m = await k.send_message(e, text, parse_mode=None, link_preview=True)
        u = getattr(e, "username", None)
        return f"https://t.me/{u}/{m.id}" if u else f"https://t.me/c/{e.id}/{m.id}"
    finally:
        await k.disconnect()


def journal(d, link):
    path = POSTS_LOG.format(ym=datetime.now().strftime("%Y-%m"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    new = not os.path.exists(path)
    with open(path, "a", encoding="utf-8") as f:
        if new:
            f.write("# Посты канала — черновик агента и что опубликовано\n\n"
                    "Пишет publish.py после кнопки «Опубликовать». Правки владельца (версии) — материал для правил стиля постов.\n\n")
        f.write(f"## {datetime.now():%Y-%m-%d %H:%M} · {d.get('topic', '')}\n- Ссылка на пост: {link}\n- Источник: {d.get('url', '')}\n")
        if len(d.get("versions", [])) > 1:
            f.write(f"- Первый черновик:\n\n{d['versions'][0]}\n\n- Замечания владельца: {' / '.join(d.get('notes', []))}\n")
        f.write(f"- Опубликовано:\n\n{d['post']}\n\n")


def main(did):
    path = f"{CACHE}/drafts/{did}.json"
    d = json.load(open(path, encoding="utf-8"))
    if d.get("status") == "published":
        return {"ok": True, "link": d.get("link"), "already": True}
    if d.get("status") != "draft":
        return {"ok": False, "error": f"черновик уже {d.get('status')}"}
    with open(LOCK, "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        link = asyncio.run(_send(d["post"]))
    d.update(status="published", link=link, published=datetime.now().isoformat(timespec="minutes"))
    json.dump(d, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    try:
        journal(d, link)
    except Exception as e:
        print("journal fail", repr(e), file=sys.stderr)
    return {"ok": True, "link": link}


if __name__ == "__main__":
    try:
        print(json.dumps(main(sys.argv[1]), ensure_ascii=False))
    except Exception as e:
        print(json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"[:300]}, ensure_ascii=False))
