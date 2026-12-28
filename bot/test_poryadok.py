"""Проверки порядка в базе без сети и Telegram: python3 bot/test_poryadok.py"""
import io, json, os, sys, tempfile, urllib.parse
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import poryadok as p

T = tempfile.mkdtemp()
p.WORKDIR, p.STATE, p.TRASH = os.path.join(T, "base"), os.path.join(T, "state.json"), os.path.join(T, "trash")
p.BIG_MB, p.GROW_MB, p.GROW_FILES = 2, 5, 20
D = date(2026, 12, 29)
sent, ok = [], 0


def eq(got, want, what):
    global ok
    assert got == want, f"{what}: получили {got!r}, ждали {want!r}"
    ok += 1


def put(rel, mb=0.0):
    f = os.path.join(p.WORKDIR, rel)
    os.makedirs(os.path.dirname(f), exist_ok=True)
    with open(f, "wb") as h:
        h.truncate(int(mb * p.MB))
    return f


def fake(url, data, timeout=0):
    sent.append({k: v[0] for k, v in urllib.parse.parse_qs(data.decode()).items()})
    return io.BytesIO(b"{}")


p.urllib.request.urlopen = fake
paths = lambda items: sorted((i["kind"], i["path"]) for i in items)
run = lambda day: p.notify("t", "1", D + timedelta(days=day))

for f in ("CLAUDE.md", ".stignore", "01_Главный контекст/а.md", ".stversions/старое/x.app/y"):
    put(f, 0.001)
put("06_Загрузки/старый ролик.mp4", 3)
put("Заметка.md", 0.001)

# первый запуск: корень показываем, прежние крупные — известны; просмотр ничего не пишет
eq(paths(p.due(D)), [("root", "Заметка.md")], "первый запуск")
eq(os.path.exists(p.STATE), False, "due не пишет память")
eq(run(0), 1, "отправлено")
eq(len(sent), 1, "одно сообщение")
eq(p.due(D + timedelta(days=1)), [], "на другой день не повторяем")
eq(len(p.due(D + timedelta(days=7))), 1, "через неделю повторяем")

# случай 25.12: программа в чужой папке корня — одна находка, без отдельных «программа», «крупный», «рост»
put("user@host.localpplications/Blender.app/Contents/lib.bin", 6)
for i in range(30):
    put(f"user@host.localpplications/Blender.app/Contents/{i}.py", 0.001)
got = p.due(D + timedelta(days=1))
eq(paths(got), [("root", "user@host.localpplications")], "одна находка на папку")
eq((got[0]["files"], got[0]["bytes"] >= 6 * p.MB), (31, True), "размер и число файлов")

# программа и код внутри проекта, новый крупный файл; переложенный старый — не новый
put("03_Проекты/01_П/X.app/Contents/a", 0.001)
put("03_Проекты/01_П/node_modules/m/n.js", 0.001)
put("03_Проекты/01_П/новый.mov", 2.5)
os.rename(os.path.join(p.WORKDIR, "06_Загрузки/старый ролик.mp4"), os.path.join(p.WORKDIR, "03_Проекты/ролик.mp4"))
os.rename(os.path.join(p.WORKDIR, "03_Проекты/ролик.mp4"), os.path.join(p.WORKDIR, "03_Проекты/старый ролик.mp4"))
got = p.due(D + timedelta(days=1))
eq(paths(got), [("app", "03_Проекты/01_П/X.app"), ("big", "03_Проекты/01_П/новый.mov"),
                ("code", "03_Проекты/01_П/node_modules"), ("root", "user@host.localpplications")], "виды находок")
eq(run(1), 4, "отправлены четыре")
kb = json.loads(sent[-1]["reply_markup"])["inline_keyboard"]
eq([len(r) for r in kb], [3] * 4, "по три кнопки")
eq(all(len(b["callback_data"].encode()) <= 64 for r in kb for b in r), True, "предел Telegram")

# кнопки: убрать → вернуть → оставить
k = p.key("user@host.localpplications")
src = os.path.join(p.WORKDIR, "user@host.localpplications")
eq(p.press("rm", k)[2], True, "можно вернуть")
eq(os.path.exists(src), False, "убрано из базы")
eq(p.press("rm", k)[0].startswith("Уже убрано"), True, "второе нажатие безвредно")
eq(p.press("back", k)[0].startswith("↩️"), True, "вернулось")
eq(os.path.exists(os.path.join(src, "Blender.app/Contents/lib.bin")), True, "содержимое цело")
p.press("ok", k)
eq([i for i in p.due(D + timedelta(days=30)) if i["key"] == k], [], "«Оставить» — больше не спрашиваем")
p.press("ok", p.key("03_Проекты/01_П/новый.mov"))
os.rename(os.path.join(p.WORKDIR, "03_Проекты/01_П/новый.mov"), os.path.join(p.WORKDIR, "06_Загрузки/новый.mov"))
eq([i for i in p.due(D + timedelta(days=30)) if i["kind"] == "big"], [], "оставленный крупный узнаём после переноса")

# убрали и появилось снова — показать сразу; занятое место не перетираем
z = p.key("Заметка.md")
p.press("rm", z)
put("Заметка.md", 0.002)
eq("Заметка.md" in [i["path"] for i in p.due(D + timedelta(days=2))], True, "появилось снова")
eq(p.press("back", z)[0].startswith("Не вернул"), True, "не перетираем новое")

# рост внутри разрешённой папки: по объёму и по числу файлов
run(2)
for i in range(4):
    put(f"06_Загрузки/пачка/{i}.bin", 1.5)
g = p.due(D + timedelta(days=3))
eq([(i["kind"], i["path"]) for i in g], [("grow", "06_Загрузки/пачка")], "рост по объёму")
run(3)
eq([len(r) for r in json.loads(sent[-1]["reply_markup"])["inline_keyboard"]], [2], "у роста нет «Убрать»")
eq(p.press("rm", g[0]["key"])[0], "Не понял кнопку.", "рост убрать нельзя")
for i in range(25):
    put(f"06_Загрузки/мелочь/{i}.txt")
eq([i["kind"] for i in p.due(D + timedelta(days=4))], ["grow"], "рост по числу файлов")
run(4)
eq(p.due(D + timedelta(days=5)), [], "рост не повторяем")

# больше шести — остаток завтра
for i in range(8):
    put(f"лишний {i}.md", 0.001)
eq(run(5), 6, "не больше шести")
eq("И ещё 2" in sent[-1]["text"], True, "сказали про остаток")
eq(len(p.due(D + timedelta(days=6))), 2, "остаток — на другой день")

# защита: путь из памяти не ведёт наружу и не трогает разрешённое; испорченная память — ошибка, а не «первый запуск»
for bad in ("../x", "/etc/passwd", "03_Проекты"):
    st = p.load(); st["items"]["zz"] = {"path": bad, "kind": "root"}; p.save(st)
    try:
        p.press("rm", "zz")
        raise SystemExit("пропустил путь " + bad)
    except ValueError:
        ok += 1
eq(p.press("rm", "нет")[2], False, "неизвестный ключ")
eq("Разобраться" in p.press("ag", z)[1], True, "задание агенту")
open(p.STATE, "w").write("{")
try:
    p.due(D)
    raise SystemExit("испорченная память принята")
except ValueError:
    ok += 1
print("ок:", ok)
