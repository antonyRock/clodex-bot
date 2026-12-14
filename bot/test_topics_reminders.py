"""Проверки без Telegram и без сервера: python3 bot/test_topics_reminders.py"""
import os, sys, tempfile
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import reminders
import topics

tmp = tempfile.mkdtemp()
topics.FILE, reminders.FILE = f"{tmp}/t.json", f"{tmp}/r.json"
ok = 0


def eq(got, want, what):
    global ok
    assert got == want, f"{what}: получили {got!r}, ждали {want!r}"
    ok += 1


# --- темы: разбор команды и автоназвания
topics.touch(1, 10, "Поездка в Китай", "агент")
topics.touch(1, 11, "Можешь дополнить", "владелец")
topics.touch(1, 12, "Ремонт")
P = lambda s: topics.parse_rename(s, 1)
eq(P("переименуй тему в Поездка в Италию"), (None, "Поездка в Италию"), "внутри темы")
eq(P("Переименуй тему «Поездка в Китай» в «Шэньчжэнь»"), (10, "Шэньчжэнь"), "старое название со своим «в»")
eq(P("переименуй тему Ремонт в Ремонт в ванной."), (12, "Ремонт в ванной"), "новое со своим «в»")
eq(P("назови тему Счета"), (None, "Счета"), "назови")
eq(P("переименуй файл в отчёт"), None, "не про тему")
eq(P("создай тему ремонт"), None, "создание — другая команда")
d = topics.load()
eq([topics.auto_named(d[k]) for k in ("10", "11", "12")], [False, True, False], "автоназвания")
eq("TOPIC_RENAME" in topics.prompt_prefix(11), True, "подсказка агенту в теме с обрезком")
eq("TOPIC_RENAME" in topics.prompt_prefix(12), False, "без подсказки в названной теме")
topics.mark(11, implicit=False)
eq(topics.auto_named(topics.load()["11"]), False, "после переименования")
topics.mark(12, removed=1)
eq(sorted(topics.alive(1)), [10, 11], "живые темы")

# --- напоминания: повтор, пока не нажмут
clock = [None]
reminders.now = lambda: clock[0]


def run(block, start, hours, press_at=None):
    """Прокрутить время по минуте, вернуть моменты показов."""
    reminders.save([])
    clock[0] = datetime.strptime(start, "%Y-%m-%d %H:%M").replace(tzinfo=reminders.TZ)
    note, rid = reminders.add(1, block)
    assert rid, note
    shown = []
    for _ in range(int(hours * 60)):
        for r, again in reminders.due():
            shown.append(clock[0].strftime("%d %H:%M"))
            if press_at and len(shown) == press_at:
                reminders.done(r["id"], reminders.occ(r["at"]))
        clock[0] += timedelta(minutes=1)
    return shown


s = run("Text: a\nAt: 2026-12-15 20:00", "2026-12-15 19:59", 14)
eq(s[:6], ["15 20:00", "15 20:15", "15 20:30", "15 21:30", "15 22:30", "16 08:00"], "15, 15, час, ночью тишина")
s = run("Text: a\nAt: 2026-12-15 23:10", "2026-12-15 23:00", 10)
eq(s[:4], ["15 23:10", "15 23:25", "15 23:40", "16 08:00"], "поздний вечер: два повтора приходят")
s = run("Text: гейт\nAt: 2026-12-15 03:00\nUntil: press", "2026-12-15 02:59", 1)
eq(s, ["15 03:00", "15 03:10", "15 03:20", "15 03:30", "15 03:40", "15 03:50"], "press — каждые 10 минут и ночью")
eq(run("Text: a\nAt: 2026-12-15 12:00", "2026-12-15 11:59", 80, press_at=3), ["15 12:00", "15 12:15", "15 12:30"], "нажал — тишина")
eq(reminders.load(), [], "нажатое разовое удалено")
s = run("Text: a\nAt: 2026-12-15 12:00", "2026-12-15 11:59", 100)
eq((s[-1] <= "17 12:00", reminders.load()), (True, []), "разовое не дольше двух суток")
s = run("Text: a\nAt: 2026-12-15 12:00\nRepeat: daily", "2026-12-15 11:59", 49)
eq([x for x in s if x.endswith("12:00")], ["15 12:00", "16 12:00", "17 12:00"], "ежедневное: каждый срок ровно один первый показ")
s = run("Text: a\nAt: 2026-12-15 12:00\nRepeat: weekly", "2026-12-15 11:59", 24 * 8)
eq((max(x for x in s if x < "22") <= "17 12:00", "22 12:00" in s), (True, True), "еженедельное: двое суток, потом следующий срок")
eq(run("Text: Слово дня: a\nAt: 2026-12-15 11:00", "2026-12-15 10:59", 30), ["15 11:00", "15 11:15", "15 11:30"], "слово дня: дальше не повторять")
eq("Не знаю" in reminders.set_owner_tz("Нарния"), True, "неизвестный город")
reminders.set_owner_tz("шанхай")
s = run("Text: a\nAt: 2026-12-15 16:00", "2026-12-15 15:59", 16)
eq(s[:5], ["15 16:00", "15 16:15", "15 16:30", "15 17:30", "16 03:00"], "ночь по Шанхаю: 23–8 там = 18–3 по Москве")
print(f"ok: {ok}")
