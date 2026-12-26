#!/usr/bin/env python3
"""«Фото» на Mac-помощнике и файлы от Mac в Telegram (С-312) — без Mac: osxphotos, AppleScript и sips подменены.
Запуск: python3 bot/test_mac_photos.py"""
import ast, http.server, json, os, sqlite3, struct, sys, tempfile, threading, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
tmp = tempfile.mkdtemp()
os.environ["CLAUDE_AI"] = os.path.join(tmp, "Claude_AI")
os.environ["HOME"] = os.path.join(tmp, "home")
os.environ.pop("MAC_PHOTOS_DO", None)
os.makedirs(os.environ["HOME"])
sys.path.insert(0, os.path.join(HERE, "..", "mac"))
import mac_agent as m  # noqa: E402

n = 0


def eq(a, b, what):
    global n
    n += 1
    assert a == b, f"{what}: {a!r} != {b!r}"


def raises(f, what, part=""):
    global n
    n += 1
    try:
        f()
    except m.PhotosError as e:
        assert part in str(e), f"{what}: {e}"
        return
    raise AssertionError(f"{what}: нет ошибки")


# --- SEND_FILE: только копии из папки экспорта ---
os.makedirs(m.EXPORT_DIR)
good = os.path.join(m.EXPORT_DIR, "a.jpg")
open(good, "wb").write(b"x")
big = os.path.join(m.EXPORT_DIR, "big.jpg")
with open(big, "wb") as f:
    f.truncate(m.SEND_SIZE + 1)
secret = os.path.join(os.environ["HOME"], "secret.jpg")
open(secret, "wb").write(b"x")
os.symlink(secret, os.path.join(m.EXPORT_DIR, "link.jpg"))
open(os.path.join(m.EXPORT_DIR, "x.sh"), "w").write("")
text, ok, bad = m.split_send_files(f"Вот\nSEND_FILE: {good}\nSEND_FILE: {secret}\nSEND_FILE: {m.EXPORT_DIR}/../../secret.jpg\n"
                                   f"SEND_FILE: {m.EXPORT_DIR}/link.jpg\nSEND_FILE: {big}\nSEND_FILE: {m.EXPORT_DIR}/x.sh\n"
                                   f"SEND_FILE: `{good}`\nконец")
eq(text, "Вот\nконец", "строки SEND_FILE убраны из текста")
eq(ok, [os.path.realpath(good)], "годен только файл из экспорта, без повторов")
eq(len(bad), 5, "чужие, ссылка наружу, большой и не тот тип — отказ")

# --- правки без кнопки невозможны ---
for op in m.PHOTOS_WRITE:
    out = []
    m.print = lambda *a, **k: out.append(" ".join(map(str, a)))
    eq(m.photos_main([op, "--selection", "20261226-120000"]), 1, f"{op} без кнопки — ошибка")
    assert "кнопки" in out[0], out
del m.print

# --- аргументы: значения не становятся опциями osxphotos ---
ap = m.photos_parser()
a = ap.parse_args(["search", "--person=Я", "--from", "2025-01-01", "--to", "2025-12-31", "--portrait", "--year", "2025"])
eq(m.query_args(a), ["--from-date=2025-01-01", "--to-date=2025-12-31", "--person=Я", "--year=2025", "--portrait"], "фильтры")
raises(lambda: m.query_args(ap.parse_args(["search", "--person=--query-eval=1"])), "значение-опция", "--person")
raises(lambda: m.query_args(ap.parse_args(["search", "--from", "вчера"])), "плохая дата", "ГГГГ")
raises(lambda: ap.parse_args(["run", "x"]), "неизвестное действие", "аргументы")
raises(lambda: m.targets(ap.parse_args(["delete", "6F6C3E1A-0000-4000-8000-000000000001"]), need_selection=True),
       "удаление без подборки", "подборке")
raises(lambda: m.targets(ap.parse_args(["export", "../../etc"])), "не uuid", "не номер")
eq(m.parse_only("2, 5,7-9,5", 10), [2, 5, 7, 8, 9], "номера кадров")
raises(lambda: m.parse_only("0-3", 10), "номер вне листа", "от 1")

# --- подборка → цели ---
os.makedirs(m.SELECT_DIR)
U = [f"6F6C3E1A-0000-4000-8000-{i:012d}" for i in range(1, 6)]
json.dump({"id": "20261226-120000", "t": time.time(), "uuids": U}, open(os.path.join(m.SELECT_DIR, "20261226-120000.json"), "w"))
eq(m.targets(ap.parse_args(["delete", "--selection", "20261226-120000", "--only", "2,4"]), True)[0], [U[1], U[3]], "кадры подборки")
raises(lambda: m.load_selection("../x"), "номер подборки", "вида")

# --- окно подтверждения ---
eq(m.dialog_ok("Удалить 3 объекта?\nОни будут удалены со всех устройств.", 3), True, "число сошлось")
eq(m.dialog_ok("Удалить 30 объектов?", 3), False, "число не сошлось")
eq(m.dialog_ok("Удалить это фото?", 1), True, "одно фото без цифры")
eq(m.dialog_ok("Удалить эти фото?", 2), False, "несколько без цифры — нет")
eq(m.dialog_ok("", 1), False, "окна нет — нет")

# --- удаление: без совпадения выделения и окна — ничего не подтверждается ---
calls = []


def fake_as(selected, dialog):
    def f(script, args=(), timeout=0, lang=""):
        calls.append((script, list(args)))
        if script is m.AS_SELECT:
            return "\n".join(u + "/L0/001" for u in selected)
        if script is m.AS_DELETE_ASK:
            return dialog
        return ""
    return f


m.query = lambda args: [{"uuid": U[0], "intrash": True}, {"uuid": U[1], "intrash": True}]
m.time.sleep = lambda s: None
_run = m.subprocess.run
for out, locked in (('"CGSSessionScreenIsLocked"=Yes', True), ('"CGSSessionScreenIsLocked"=No', False), ("", False)):
    m.subprocess.run = lambda *a, **k: m.subprocess.CompletedProcess(a, 0, stdout=out, stderr="")
    eq(m.screen_locked(), locked, f"экран: {out}")
m.subprocess.run = _run
m.screen_locked = lambda: True
m.applescript = fake_as([U[0], U[1]], "Удалить 2 объекта?")
raises(lambda: m.photos_delete([U[0], U[1]]), "экран заблокирован", "заблокирован")
eq(calls, [], "под блокировкой «Фото» не трогаем")
m.screen_locked = lambda: False
m.applescript = fake_as([U[0], U[1], U[2]], "Удалить 2 объекта?")
raises(lambda: m.photos_delete([U[0], U[1]]), "выделилось лишнее", "выделилось не то")
eq([c for c in calls if c[0] in (m.AS_DELETE_ASK, m.AS_KEY)], [], "до Cmd+Delete не дошло")
calls.clear()
m.applescript = fake_as([U[0], U[1]], "Удалить 20 объектов?")
raises(lambda: m.photos_delete([U[0], U[1]]), "окно не сошлось", "отменил")
eq([c[1] for c in calls if c[0] is m.AS_KEY], [["no"]], "нажата отмена, не «удалить»")
calls.clear()
m.applescript = fake_as([U[0], U[1]], "Удалить 2 объекта?")
done, want, album = m.photos_delete([U[0], U[1]])
eq((done, want), (2, 2), "удалено и проверено по базе")
eq([c[1] for c in calls if c[0] is m.AS_KEY], [["yes"]], "подтверждено один раз")

# --- лист-превью: BMP 24 и 32 бит → сетка с номерами ---


def bmp32(path, w, h, bgra):
    px = bytes(bgra) * (w * h)
    hdr = struct.pack("<IiiHHIIiiII", 40, w, -h, 1, 32, 3, len(px), 0, 0, 0, 0) + struct.pack("<III", 0xFF0000, 0xFF00, 0xFF)
    open(path, "wb").write(b"BM" + struct.pack("<IHHI", 14 + len(hdr) + len(px), 0, 0, 14 + len(hdr)) + hdr + px)


red = os.path.join(tmp, "red.bmp")
m.bmp_write(red, 100, 50, [bytearray(b"\x00\x00\xff" * 100) for _ in range(50)])   # BGR → красный
eq(m.bmp_read(red)[2][0][:3], bytearray(b"\x00\x00\xff"), "BMP 24 бит: строки в порядке BGR, как пишет bmp_write")
blue = os.path.join(tmp, "blue.bmp")
bmp32(blue, 40, 80, [255, 0, 0, 255])
w, h, rows = m.bmp_read(blue)
eq((w, h, bytes(rows[0][:3])), (40, 80, b"\xff\x00\x00"), "BMP 32 бит с масками, сверху вниз → BGR")
out = os.path.join(tmp, "sheet.bmp")
m.sheet_compose([(red, 1), (blue, 12), (None, 3)], out, cols=2, cell=100)
W, H, rows = m.bmp_read(out)
eq((W, H), (2 * 108 + 8, 2 * (100 + 28 + 8) + 8), "размер сетки")
eq(bytes(rows[8 + 50][(8 + 50) * 3:(8 + 50) * 3 + 3]), bytes(m.bmp_read(red)[2][0][:3]), "миниатюра 1 в центре клетки")
eq(bytes(rows[8 + 50][(116 + 50) * 3:(116 + 50) * 3 + 3]), bytes(m.bmp_read(blue)[2][0][:3]), "миниатюра 2 в центре клетки")
eq(bytes(rows[144 + 50][(8 + 50) * 3:(8 + 50) * 3 + 3]), b"\xcc\xcc\xcc", "нет миниатюры — серая клетка")
digit_row = rows[8 + 100 + 4]
eq(b"\x00\x00\x00" in bytes(digit_row[8 * 3:108 * 3]), True, "номер под кадром нарисован")

# --- sql: только чтение ---
db = os.path.join(tmp, "media.sqlite")
c = sqlite3.connect(db)
c.execute("create table photos(uuid text, date text)")
c.execute("insert into photos values ('u1', '2025-03-18')")
c.commit()
c.close()
m.MEDIA_DB = db
eq(m.media_sql("SELECT uuid FROM photos WHERE date LIKE '2025%'", "media"), (["uuid"], [("u1",)]), "чтение базы")
raises(lambda: m.media_sql("DELETE FROM photos", "media"), "правка базы", "SELECT")
raises(lambda: m.media_sql("SELECT 1; DROP TABLE photos", "media"), "две команды", "один")
raises(lambda: m.media_sql("WITH x AS (SELECT 1) INSERT INTO photos SELECT 'a','b'", "media"), "запись через WITH", "sql")
raises(lambda: m.media_sql("SELECT load_extension('x')", "media"), "расширения", "sql")

# --- запуск задачи: права по режиму, файлы из ответа ---
seen = {}


class P:
    returncode = 0
    stderr = ""

    def __init__(self, cmd, env):
        seen["cmd"], seen["env"] = cmd, env
        self.stdout = json.dumps({"result": f"Нашёл портрет.\nSEND_FILE: {good}", "is_error": False})


m.yandex_open = lambda: False
m.chrome_open = lambda: False
m.proxy_start = lambda: 0
m.claude_bin = lambda: "/bin/claude"
real_run = m.subprocess.run
m.subprocess.run = lambda cmd, **k: P(cmd, k.get("env", {}))
os.environ["MAC_PHOTOS_DO"] = "1"   # пришло снаружи — в задачу «узнать» не попадает
ok, text, files = m.run_task("пришли мой портрет за 2025")
allowed = seen["cmd"][seen["cmd"].index("--allowedTools") + 1: seen["cmd"].index("--disallowedTools")]
pc = m.photos_cmd()
eq((ok, text, files), (True, "Нашёл портрет.", [os.path.realpath(good)]), "ответ и файл")
eq(f"Bash({pc} search:*)" in allowed and f"Bash({pc} export:*)" in allowed, True, "поиск и экспорт — в «узнать»")
eq([x for x in allowed if " delete:" in x or " album-add:" in x], [], "правок в «узнать» нет")
eq("MAC_PHOTOS_DO" in seen["env"], False, "метки «выполнить» в «узнать» нет")
eq([x for x in allowed if x.startswith("Bash(") and "--photos" not in x and "chrome_dlya_agenta" not in x], [],
   "другой оболочки нет")
ok, text, files = m.run_task("удали подборку", confirmed=True)
allowed = seen["cmd"][seen["cmd"].index("--allowedTools") + 1: seen["cmd"].index("--disallowedTools")]
eq(f"Bash({pc} delete:*)" in allowed, True, "удаление — после кнопки")
eq(seen["env"].get("MAC_PHOTOS_DO"), "1", "метка «выполнить» после кнопки")
m.subprocess.run = real_run
os.environ.pop("MAC_PHOTOS_DO")

# --- сервер: приём файлов к идущей задаче и передача боту ---
os.environ["ROUTER_RELAY_TOKEN"] = os.path.join(tmp, "token")
open(os.environ["ROUTER_RELAY_TOKEN"], "w").write("k")
os.environ["MAC_FILES"] = os.path.join(tmp, "mac-files")
sys.path.insert(0, HERE)
import router_relay as rr  # noqa: E402

srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), rr.H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_port}"
op = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def post(path, data, **hdr):
    try:
        r = op.open(urllib.request.Request(base + path, data=data, headers=hdr), timeout=10)
        return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


rr.mac["running"] = {"id": "m7", "text": "пришли фото", "chat": "1", "since": time.time()}
K = {"X-Router-Key": "k", "X-Task-Id": "m7"}
eq(post("/mac/file", b"jpeg", **{**K, "X-Router-Key": "x", "X-File-Name": "a.jpg"})[0], 403, "без ключа")
eq(post("/mac/file", b"jpeg", **{**K, "X-Task-Id": "m6", "X-File-Name": "a.jpg"})[0], 409, "не идущая задача")
eq(post("/mac/file", b"#!", **{**K, "X-File-Name": "run.sh"})[0], 400, "не тот тип")
eq(post("/mac/file", b"jpeg", **{**K, "X-File-Name": urllib.parse.quote("../../Лист 1.jpg")})[0], 200, "лист принят")
for i in range(rr.MAC_FILE_MAX - 1):
    post("/mac/file", b"jpeg", **{**K, "X-File-Name": f"{i}.jpg"})
eq(post("/mac/file", b"jpeg", **{**K, "X-File-Name": "lishnii.jpg"})[0], 429, "больше 10 — отказ")
eq(post("/mac/result", json.dumps({"id": "m7", "ok": True, "text": "готово"}).encode(), **K)[0], 200, "ответ")
done = rr.mac["done"][-1]
eq(len(done["files"]), rr.MAC_FILE_MAX, "файлы ушли боту с ответом")
eq(os.path.basename(done["files"][0]), "01_Лист 1.jpg", "имя без папок, с номером")
eq(os.path.dirname(done["files"][0]), os.path.join(os.environ["MAC_FILES"], "m7"), "в папке задачи")
eq(open(done["files"][0], "rb").read(), b"jpeg", "содержимое")
eq(post("/mac/file", b"jpeg", **{**K, "X-File-Name": "a.jpg"})[0], 409, "задача закончилась — не принимается")

# --- бот: шлёт только файлы из папки router-relay ---
src = open(os.path.join(HERE, "bot.py"), encoding="utf-8").read()
fn = next(x for x in ast.parse(src).body if isinstance(x, ast.FunctionDef) and x.name == "mac_files")
ns = {"os": os, "MAC_FILES": os.path.realpath(os.environ["MAC_FILES"])}
exec(compile(ast.Module([fn], []), "bot.py", "exec"), ns)
eq(ns["mac_files"]({"files": [done["files"][0], secret, os.path.join(os.environ["MAC_FILES"], "m7", "..", "..", "secret.jpg")]}),
   [os.path.realpath(done["files"][0])], "чужие пути бот не шлёт")
eq('MAC_FILES = os.path.realpath("/root/Claude_кэш/mac-files")' in src and
   'os.environ.get("MAC_FILES", "/root/Claude_кэш/mac-files")' in open(os.path.join(HERE, "router_relay.py")).read(),
   True, "бот и router-relay смотрят в одну папку")

print(f"ок: {n} проверок")
