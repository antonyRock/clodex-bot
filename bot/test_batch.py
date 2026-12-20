"""Проверки склейки сообщений без Telegram: python3 bot/test_batch.py"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import batch

ok = 0


def eq(got, want, what):
    global ok
    assert got == want, f"{what}: получили {got!r}, ждали {want!r}"
    ok += 1


def reset():
    batch._pend.clear(); batch._busy = 0; batch._last_busy = 0.0


T = 1000.0
# одно сообщение — без заголовка, как раньше
reset(); batch.add(1, None, "привет", order=5); batch._pend[(1, None)]["last"] = T
eq(batch.ready(T + 1), [], "рано: тишины ещё нет")
eq(batch.ready(T + 3), [(1, None, "привет", None)], "одно сообщение уходит как есть")
eq(batch.ready(T + 10), [], "второй раз не уходит")

# ответ + пересланное: один запрос, в порядке отправки, цель диалога — от ответа
reset()
batch.add(1, None, "[Переслано от: Денис]\nгде хостинг?", None, order=11)
batch.add(1, None, "что ему ответить", ("claude", "sid1"), order=10)
batch._pend[(1, None)]["last"] = T
r = batch.ready(T + 3)
eq(len(r), 1, "склеено в один запрос")
eq(r[0][3], ("claude", "sid1"), "цель диалога сохранена")
eq(r[0][2].startswith(batch.HEAD), True, "заголовок «один запрос»")
eq(r[0][2].index("что ему ответить") < r[0][2].index("где хостинг"), True, "порядок отправки")

# разные темы не склеиваются
reset(); batch.add(1, None, "а", order=1); batch.add(1, 7, "б", order=2)
for k in batch._pend: batch._pend[k]["last"] = T
eq(sorted(x[1] or 0 for x in batch.ready(T + 3)), [0, 7], "темы отдельно")

# пока бот разбирает входящее (голосовое) — не отправлять
reset(); batch.add(1, None, "текст", order=1); batch._pend[(1, None)]["last"] = T
with batch.handling():
    eq(batch.ready(T + 5), [], "занят разбором")
batch._last_busy = T + 5
eq(batch.ready(T + 6), [], "сразу после разбора ждём тишину")
eq(len(batch.ready(T + 8.1)), 1, "после тишины уходит")

# альбом ещё собирается — текст ждёт
reset(); batch.add(1, None, "подпись", order=3); batch._pend[(1, None)]["last"] = T
eq(batch.ready(T + 5, hold={(1, None)}), [], "ждём альбом")
eq(len(batch.ready(T + 5)), 1, "альбом добавлен — уходит")

print(f"ok: {ok} проверок")
