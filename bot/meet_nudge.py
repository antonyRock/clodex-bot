#!/usr/bin/env python3
"""Встречи: напоминания в Telegram (решение владельца 2026-12-06).
Дважды в день (10:00 и 19:00): встреча через 0–2 дня, а повестки нет — «Подготовить вопросы?»;
встреча прошла (вечером — и сегодняшняя), а итогов нет — «Пришли расшифровку или наговори, что решили».
Какие встречи — решает meetings_followup() в модуле проверки базы задач (тот же код читает справка на Mac).
Одно и то же напоминание — не чаще раза в день. Без ИИ — токены не тратит.
Ответ на сообщение бот разносит сам (bot.py, with_meet; данные — meet_nudge_last.json).
Запуск: meet_nudge.py — отправить; meet_nudge.py print — показать, ничего не отправлять и не запоминать."""
import html, json, sys
from datetime import date, datetime, timedelta

sys.path.insert(0, "/root/tg-bot")
from brief import registry, send  # noqa: E402

LAST = "/root/tg-bot/meet_nudge_last.json"
STATE = "/root/tg-bot/meet_nudge_state.json"   # {"prep:Р-240": "2026-12-06", ...}
WHEN = {0: "сегодня", 1: "завтра", 2: "послезавтра"}
WD = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]


def day(m):
    d = date.fromisoformat(m["date"])
    return f"{WD[d.weekday()]} {d:%d.%m}" + (f" {m['time']}" if m["time"] else "")


def text_of(items):
    e = html.escape
    prep = [m for m in items if m["kind"] == "prep"]
    summ = [m for m in items if m["kind"] == "summary"]
    blocks = ["🗓 <b>Встречи</b>"]
    n = 0
    if prep:
        lines = []
        for m in prep:
            n += 1
            m["n"] = n
            lines.append(f"{n}. {WHEN.get(m['days'], '')} {day(m)} — {e(m['title'])}".replace("  ", " "))
        blocks.append("📝 <b>Скоро встреча, повестки нет — подготовить вопросы?</b>\n\n" + "\n\n".join(lines))
    if summ:
        lines = []
        for m in summ:
            n += 1
            m["n"] = n
            lines.append(f"{n}. {day(m)} — {e(m['title'])}")
        blocks.append("✅ <b>Встреча прошла, итогов нет</b>\n\n" + "\n\n".join(lines)
                      + "\n\nПришли расшифровку или наговори голосом 3–5 фраз: что решили, кто что делает, к какому сроку.")
    blocks.append("↩️ <i>Ответь на это сообщение: «1 да» — сделаю повестку; голосовое или расшифровка — запишу итоги; "
                  "«не было» / «перенесли на …» — поправлю запись</i>")
    return "\n\n\n".join(blocks)


if __name__ == "__main__":
    try:
        state = json.load(open(STATE, encoding="utf-8"))
    except Exception:
        state = {}
    today = date.today().isoformat()
    items = [m for m in registry().meetings_followup()
             if state.get(f"{m['kind']}:{m['id']}") != today]
    if not items:
        print("нечего напоминать")
        sys.exit()
    msg = text_of(items)
    if len(sys.argv) > 1 and sys.argv[1] == "print":
        print(msg)
        sys.exit()
    r = send(msg)
    for m in items:
        state[f"{m['kind']}:{m['id']}"] = today
    cutoff = (date.today() - timedelta(days=30)).isoformat()
    state = {k: v for k, v in state.items() if v >= cutoff}
    json.dump(state, open(STATE, "w"), ensure_ascii=False)
    json.dump({"sent": datetime.now().isoformat(timespec="minutes"), "message_id": r["result"]["message_id"],
               "items": [{k: m[k] for k in ("n", "id", "kind", "date", "title", "project")} for m in items]},
              open(LAST, "w"), ensure_ascii=False)
    print("отправлено:", ", ".join(m["id"] for m in items))
