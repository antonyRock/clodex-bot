#!/usr/bin/env python3
"""«Руки mini» (С-313): MCP, ключи, кнопка владельца и путь бота — сквозь настоящий router_relay, без Mac и «Фото».
Запуск: python3 bot/test_ruki_mini.py"""
import http.server, json, os, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
MAC = os.path.join(HERE, "..", "mac")
tmp = tempfile.mkdtemp()
home = os.path.join(tmp, "home")
os.makedirs(home)
tok = os.path.join(tmp, "relay.token")
open(tok, "w").write("relay-key")
sec = os.path.join(tmp, "Доступы.md")
open(sec, "w").write("- ключ агента роутера: `relay-key`\n")
stub = os.path.join(tmp, "agent.py")     # запущен — показывает команду; импортирован — настоящий mac_agent
open(stub, "w").write(f'''import json, os, sys
if __name__ == "__main__":
    print(json.dumps({{"argv": sys.argv[1:], "do": os.environ.get("MAC_PHOTOS_DO")}}, ensure_ascii=False))
    if "sheet" in sys.argv: print("SEND_FILE: " + os.environ["TEST_FILE"])
    sys.exit(3 if "--name=сбой" in sys.argv else 0)
sys.path.insert(0, {os.path.abspath(MAC)!r})
import mac_agent as _m
globals().update({{k: v for k, v in vars(_m).items() if not k.startswith("__")}})
''')
os.environ.update(HOME=home, CLAUDE_AI=os.path.join(tmp, "Claude_AI"), ROUTER_RELAY_TOKEN=tok, ROUTER_SECRETS=sec,
                  MAC_FILES=os.path.join(tmp, "files"), RUKI_AGENT=stub, RUKI_CONF=os.path.join(tmp, "conf"),
                  RUKI_LOG=os.path.join(tmp, "ruki.log"), RUKI_JOBS=os.path.join(tmp, "jobs"),
                  RUKI_BLENDER=os.path.join(tmp, "blender"), RUKI_SANDBOX=os.path.join(tmp, "sandbox-exec"))
os.environ.pop("MAC_PHOTOS_DO", None)
sys.path[:0] = [HERE, MAC]
import router_relay as relay  # noqa: E402

rs = http.server.ThreadingHTTPServer(("127.0.0.1", 0), relay.H)
R = f"http://127.0.0.1:{rs.server_port}"
os.environ["MAC_RELAY"] = R + "/mac"
import mac_agent as m, ruki_mini as r  # noqa: E402

hs = http.server.ThreadingHTTPServer(("127.0.0.1", 0), r.H)
U = f"http://127.0.0.1:{hs.server_port}"
m.RUKI_URL = U + "/run"
os.makedirs(os.path.join(home, ".config"), exist_ok=True)
os.symlink(os.environ["RUKI_CONF"], os.path.join(home, ".config/ruki-mini"))
for s in (rs, hs):
    threading.Thread(target=s.serve_forever, daemon=True).start()
r.init()
CK, BK = r.key("client.key"), r.key("button.key")
os.makedirs(m.EXPORT_DIR)
os.makedirs(m.SELECT_DIR)
photo = os.path.join(m.EXPORT_DIR, "01.jpg")
open(photo, "wb").write(b"jpeg")
os.environ["TEST_FILE"] = photo
n = 0


def ok(cond, what):
    global n
    n += 1
    assert cond, what


def post(url, body, **h):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", **h})
    try:
        x = urllib.request.urlopen(req, timeout=20)
        return x.status, json.loads(x.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def rpc(method, params=None, **h):
    return post(U + "/mcp", {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
                **{"Authorization": "Bearer " + CK, "User-Agent": "codex/1", **h})


def call(tool_, **args):
    return rpc("tools/call", {"name": tool_, "arguments": args})[1]["result"]


nomer = [0]


def pressed(tool_, id=None, ts=None, **args):
    """Действие после кнопки: как его шлёт Mac-помощник — с номером задачи и её временем."""
    nomer[0] += 1
    return post(U + "/run", {"tool": tool_, "args": args, "confirmed": True, "id": id or f"m{nomer[0]}",
                             "ts": ts or time.time()}, **{"X-Ruki-Key": BK})[1]


get = lambda p, **h: json.loads(urllib.request.urlopen(urllib.request.Request(R + p, headers=h), timeout=20).read() or b"null")

# --- ключи ---
ok(CK != BK and oct(os.stat(os.path.join(os.environ["RUKI_CONF"], "client.key")).st_mode)[-3:] == "600", "ключи разные и закрыты")
ok(rpc("tools/list", Authorization="Bearer x")[0] == 401, "чужой ключ")
ok(rpc("tools/list", Origin="http://evil")[0] == 403, "страница в браузере не пройдёт")
ok(post(U + "/run", {"tool": "photos_delete", "confirmed": True}, **{"X-Ruki-Key": CK})[0] == 401, "ключ нейросети не открывает /run")
# --- MCP ---
ok(rpc("initialize", {"protocolVersion": "2025-03-26"})[1]["result"]["protocolVersion"] == "2025-03-26", "версия протокола")
ok(post(U + "/mcp", {"jsonrpc": "2.0", "method": "notifications/initialized"}, Authorization="Bearer " + CK)[0] == 202, "уведомление")
tl = {t["name"]: t for t in rpc("tools/list")[1]["result"]["tools"]}
ok(set(tl) == set(r.TOOLS) and tl["photos_delete"]["annotations"]["destructiveHint"], "список инструментов")
ok(rpc("нет")[1]["error"]["code"] == -32601, "неизвестный метод")
# --- чтение ---
x = json.loads(call("photos_search", person="Я", year="2025", favorite=True, limit=5)["content"][0]["text"])
ok(x == {"argv": ["--photos", "search", "--person=Я", "--year=2025", "--favorite", "--limit=5"], "do": None}, x)
for bad in ({"person": "--uuid"}, {"нет": "1"}, {"limit": "много"}, {"name": "a\nb"}, {"name": "сбой"}):
    ok(call("photos_search", **bad)["isError"], f"отказ: {bad}")
ok(call("photos_lists", what="sql")["isError"], "только списки из набора")
ok(call("photos_nope")["isError"], "нет инструмента")
ok("01.jpg" in call("photos_sheet", screenshot=True)["content"][0]["text"], "лист: путь файла в ответе")
# --- правка без кнопки: ни прямо, ни словом confirmed ---
sid = "20261226-120000"
ids = [f"{i:08X}-0000-0000-0000-000000000000" for i in range(1, 4)]
def selection(t):
    json.dump({"id": sid, "t": t, "uuids": ids, "items": [{"дата": f"2025-01-0{i}", "файл": f"IMG_{i}.PNG"} for i in (1, 2, 3)]},
              open(os.path.join(m.SELECT_DIR, sid + ".json"), "w"))
selection(time.time())
ok(call("photos_delete", selection=sid, confirmed=True)["isError"], "лишний аргумент confirmed — отказ")
ok(call("photos_delete", selection="20200101-000000")["isError"] and not relay.mac["pending"], "нет подборки — нет кнопки")
selection(time.time() - 49 * 3600)
ok(call("photos_delete", selection=sid)["isError"] and not relay.mac["pending"], "старая подборка — нет кнопки")
selection(time.time())
a = call("photos_delete", selection=sid, only="2")
ok(not a["isError"] and "Ничего ещё не сделано" in a["content"][0]["text"], a)
ok(not relay.mac["queue"], "до кнопки на Mac ничего не ушло")
d = [x for x in get("/mac/done") if x["kind"] == "confirm"][0]
ok("удалённые»: 1" in d["text"] and "№ 2 · 2025-01-02 · IMG_2.PNG" in d["text"] and "codex" in d["src"], d)
ok(post(R + "/mac/confirm", {"id": d["id"], "token": "x", "ok": True})[0] == 404, "чужой токен кнопки")
ok(post(R + "/mac/ask", {"text": "x", "ruki": {"tool": "photos_delete"}})[0] == 403, "просьба о кнопке без ключа")
ok(post(R + "/mac/ask", {"text": "x", "ruki": {"tool": "../x"}}, **{"X-Router-Key": "relay-key"})[0] == 400, "не действие")
KEY = {"X-Router-Key": "relay-key"}


def mac_step():
    """Один оборот mac_agent.loop: взять задачу, выполнить через «Руки», вернуть ответ."""
    t = get("/mac/poll", **KEY)
    good, text, files = m.ruki_run(t)
    bad = m.upload_files(KEY, t["id"], files)
    assert not bad, bad
    post(R + "/mac/result", {"id": t["id"], "ok": good, "text": text}, **KEY)
    return t, text


relay.mac["seen"] = time.time()
ok(post(R + "/mac/confirm", {"id": d["id"], "token": d["token"], "ok": True})[1]["ok"], "кнопка нажата")
t, text = mac_step()
ok(t["confirmed"] and json.loads(text) == {"argv": ["--photos", "delete", f"--selection={sid}", "--only=2"], "do": "1"}, text)
ok(post(R + "/mac/confirm", {"id": d["id"], "token": d["token"], "ok": True})[0] == 404, "второй раз кнопка не сработает")
ok([x["kind"] for x in get("/mac/done")] == ["result"], "итог удаления — сообщением владельцу")
# --- путь бота: mac_cmd.py run ---
src = open(os.path.join(HERE, "mac_cmd.py"), encoding="utf-8").read().replace("http://127.0.0.1:8097", R)
cmd = os.path.join(tmp, "mac_cmd.py")
open(cmd, "w").write(src)
def bot(*a):
    p = subprocess.Popen([sys.executable, cmd, "run", *a], stdout=subprocess.PIPE, text=True)
    t, text = mac_step()
    out = p.communicate(timeout=20)[0]
    return p.returncode, out, t
code, out, t = bot("photos_sheet", "screenshot=1", "place=Москва Сити")
ok(code == 0 and '"--place=Москва Сити"' in out and "--screenshot" in out, out)
sent = out.strip().splitlines()[-1]
ok(sent.startswith("SEND_FILE: " + os.environ["MAC_FILES"]) and open(sent[11:], "rb").read() == b"jpeg", "файл дошёл до бота")
ok(get("/mac/done") == [], "тихая задача: отдельного сообщения нет")
code, out, t = bot("photos_album_add", "album=Проба", f"selection={sid}")
ok("Ничего ещё не сделано" in out and [x["kind"] for x in get("/mac/done")] == ["confirm"], out)
ok(subprocess.run([sys.executable, cmd, "run", "photos_search", "Москва"], capture_output=True).returncode == 2, "аргумент без имени")
p = subprocess.Popen([sys.executable, cmd, "tools"], stdout=subprocess.PIPE, text=True)
mac_step()
out = p.communicate(timeout=20)[0]
ok(all(t in out for t in r.TOOLS), "список инструментов для бота")
# --- состояние, программы, долгие задачи ---
ok("Нагрузка" in call("mini_status")["content"][0]["text"], "состояние")
ok(call("app_open", name="НетТакой")["isError"] and call("app_open", name="../bin/sh")["isError"], "только установленные программы")
open(os.environ["RUKI_BLENDER"], "w").write('#!/bin/bash\necho "аргументы: $*"\nfor a in "$@"; do case "$a" in */kadr_*) touch "${a%####}0001.png";; esac; done\nsleep "${SLOW:-0}"\n')
os.chmod(os.environ["RUKI_BLENDER"], 0o755)
os.makedirs(os.path.join(home, "Claude_кэш/x"), exist_ok=True)
blend = os.path.join(home, "Claude_кэш/x/сцена.blend")
open(blend, "w").close()
for bad in ("/etc/hosts", os.path.join(home, "Claude_кэш/../y.blend"), blend + "1"):
    ok(call("blender_render", file=bad)["isError"], f"не рендерить {bad}")
ok("Ничего ещё не сделано" in call("blender_render", file=blend)["content"][0]["text"] and not r.procs, "рендер — после кнопки")
ok("сцена.blend, кадры 1–1" in get("/mac/done")[0]["text"], "текст кнопки рендера")
def job(slow):
    os.environ["SLOW"] = str(slow)
    x = pressed("blender_render", file=blend, **{"from": "1", "to": "3"})
    return x["text"].split("Задача ")[1].split(",")[0]
j1 = job(30)
x = call("job_status", id=j1)["content"][0]["text"]
ok("идёт" in x and "файлов" in x and "из 3" in x, x)
ok(not pressed("blender_render", file=blend)["ok"], "вторая сразу — отказ")
ok("Остановил" in call("job_stop", id=j1)["content"][0]["text"], "остановка")
def done_msg():
    for _ in range(50):
        d = get("/mac/done")
        if d: return d[0]
        time.sleep(0.1)
d = done_msg()
ok(not d["ok"] and "остановлена" in d["text"], d)
time.sleep(1.1)
j2 = job(0)
d = done_msg()
ok(d["ok"] and "готово" in d["text"] and j2 in d["text"], d)
ok("-Y" in call("job_status", id=j2)["content"][0]["text"], "скрипты внутри .blend выключены")
ok(call("job_files", id=j2)["content"][0]["text"].count(".png") == 1 and call("job_files", id="../../etc")["isError"], "файлы задачи")
ok(post(R + "/mac/notify", {"text": "x"})[0] == 403, "сообщение без ключа")
# не дождались — ответ придёт сообщением
i = post(R + "/mac/enqueue", {"text": "x", "quiet": True, "ruki": {"tool": "photos_check", "args": {}}})[1]["id"]
ok(get(f"/mac/wait?id={i}&sec=1") == {"wait": True}, "ожидание кончилось")
mac_step()
ok([x["kind"] for x in get("/mac/done")] == ["result"], "опоздавший ответ — сообщением")
# --- код для Blender ---
fake = lambda path, body: (open(path, "w").write(body), os.chmod(path, 0o755))
KOD = "import bpy\n# СЕКРЕТНАЯ-СТРОКА\nбpy = 1\n" + "x = 1\n" * 30 + "# конец-кода\n"
relay.mac["pending"].clear()
ok("sandbox-exec" in call("blender_script", code=KOD)["content"][0]["text"] and not relay.mac["pending"], "нет песочницы — отказ")
# поддельная песочница: пишет, с чем её вызвали, и выполняет команду дальше без Blender
fake(os.environ["RUKI_SANDBOX"], '#!/bin/bash\n[ "$1" = "-f" ] || exit 9\necho "профиль: $2"\necho "HOME=$HOME TMPDIR=$TMPDIR OUT=$OUT PWD=$PWD КЛЮЧ=${ROUTER_SECRETS:-нет}"\n'
     'shift 2\necho "команда: $*"\nfor a in "$@"; do k="$a"; done\ncp "$k" "$OUT/kod-kopia.py"\nln -s "' + sec + '" "$OUT/ssylka.png"; mkdir "$OUT/папка"\nexit 0\n')
get("/mac/done")
x = call("blender_script", code=KOD, file=blend)
ok("Ничего ещё не сделано" in x["content"][0]["text"], x)
d = get("/mac/done")[0]
ok("sha256" in d["text"] and "import bpy" in d["text"] and "сцена.blend" in d["text"] and "конец-кода" not in d["text"], d["text"])
sent = relay.mac["pending"][d["id"]]["ruki"]["args"]
ok(set(sent) == {"sha", "stamp", "file"} and "конец-кода" not in json.dumps(relay.mac["pending"], ensure_ascii=False), "код на сервер не уходит")
kod = os.path.join(r.CODE, sent["sha"] + ".py")
ok(open(kod, encoding="utf-8").read() == KOD and oct(os.stat(kod).st_mode)[-3:] == "600", "код у службы, закрыт")
ok(call("blender_script", sha=sent["sha"])["isError"] and call("blender_script", code=KOD, sha=sent["sha"])["isError"], "хэш нейросеть подставить не может")
ok(not post(U + "/run", {"tool": "blender_script", "args": sent}, **{"X-Ruki-Key": BK})[1]["ok"], "и бот без кнопки — тоже")
ok(not pressed("blender_script", code=KOD)["ok"], "после кнопки — только по хэшу")
open(kod, "a").write("#")
ok("не тот" in pressed("blender_script", **sent)["text"], "код на диске подменили — не запускаю")
r.private(kod, KOD)
ok("изменился" in pressed("blender_script", **{**sent, "stamp": "1:1"})["text"], "исходный .blend подменили — не запускаю")
time.sleep(1.1)
x = pressed("blender_script", **sent)
ok(x["ok"], x)
jid = x["text"].split("Задача ")[1].split(",")[0]
d = done_msg()
ok(d["ok"], d)
J = os.path.realpath(r.job_path(jid))
x = call("job_status", id=jid, lines=20)["content"][0]["text"]
ok(f"HOME={J}/home TMPDIR={J}/tmp OUT={J}/out PWD={J}/out КЛЮЧ=нет" in x, "окружение чистое, всё внутри задачи: " + x)
ok(f"{os.environ['RUKI_BLENDER']} -b --factory-startup -Y {os.path.realpath(blend)}" in x and "--python " + J in x, "команда Blender")
ok(open(os.path.join(J, "out/kod-kopia.py"), encoding="utf-8").read() == KOD, "выполнен ровно присланный код")
x = post(U + "/run", {"tool": "job_files", "args": {"id": jid}}, **{"X-Ruki-Key": BK})[1]
ok([os.path.basename(f) for f in x["files"]] == ["kod-kopia.py"] and "папка" in x["text"], "ссылка из песочницы наружу файлом не считается")
os.rename(J + "/out", J + "/out2"); os.symlink(home, J + "/out")
ok(r.job_out(jid) == ([], []), "папку результата подменили ссылкой — ничего не отдаём")
# профиль — текстом: вложенная песочница на машине разработки не запускается
P = open(os.path.join(J, "pesochnitsa.sb"), encoding="utf-8").read().splitlines()
at = lambda start: next(i for i, l in enumerate(P) if l.startswith(start))
ok(P[0] == "(version 1)" and "(deny network*)" in P and "(deny file-write*)" in P and "(deny process-exec*)" in P and "(deny mach-lookup)" in P,
   "сеть, запись, запуск программ и службы закрыты целиком")
ok(not any(l.startswith(("(allow network", "(allow file*", "(allow file-read* (subpath \"/Users\")")) for l in P), "сеть и дом не открываются обратно")
ok(f'(subpath "{os.path.realpath(home)}")' in P[at("(deny file-read*")] and '(subpath "/Users")' in P[at("(deny file-read*")], "дом закрыт для чтения целиком")
ok(at("(deny file-read*") < at("(allow file-read* (subpath") and at("(deny file-write*)") < at("(allow file-write*"), "порядок: последнее правило главнее")
w = P[at("(allow file-write*")]
ok(all(f'(subpath "{J}/{x}")' in w for x in ("out", "tmp", "home")) and f'(subpath "{J}")' not in w, "запись — только внутрь out, tmp, home")
ok(P[at("(allow file-write*") + 1] == f'(deny file-write* (literal "{J}/out") (literal "{J}/tmp") (literal "{J}/home"))', "сами папки не подменить")
ok(f'(allow file-read* (literal "{os.path.realpath(blend)}"))' in P, "из дома — только указанный .blend")
ok(not any(x in "".join(P) for x in ("windowserver", "SecurityServer", "pasteboard", "launchservices", "tccd")), "экран, ключи, буфер и программы закрыты")
ok(r.sb('а"б\\в') == '"а\\"б\\\\в"', "кавычка в имени папки не ломает профиль")
ok(all(l.count("(") == l.count(")") for l in P), "скобки сходятся")
ok(call("blender_script", code="x" * (100 * 1024 + 1))["isError"] and call("blender_script", code="  ")["isError"], "больше 100 КБ и пустое — отказ")
ok("СЕКРЕТНАЯ-СТРОКА" not in open(os.environ["RUKI_LOG"], encoding="utf-8").read(), "код в журнал не попадает")
# --- сборка программ ---
APP = os.path.join(home, "sborka")
os.makedirs(os.path.join(APP, "scripts")), os.makedirs(os.path.join(APP, "dist")), os.makedirs(os.path.join(APP, ".build/x"))
open(os.path.join(APP, "dist/старое"), "w").close(), open(os.path.join(APP, "main.txt"), "w").write("исходник")
fake(os.path.join(APP, "scripts/build.sh"), '#!/bin/bash\nset -e\necho "версия=$1 дом=$HOME где=$PWD"\necho лог > .build/last.log\n[ ! -e .build/x ]\n'
     '[ ! -e dist ]\nmkdir dist "dist/Проба.app"; cp main.txt "dist/Проба $1.dmg"\n')
r.APPS.clear(); r.APPS["proba"] = {"dir": APP, "cmd": "./scripts/build.sh"}
ok("proba: папку меняли" in call("app_builds")["content"][0]["text"], "список рецептов — без кнопки")
for bad in ({"name": "другая", "version": "1.0"}, {"name": "proba", "version": "1.0; rm -rf /"}, {"name": "proba", "version": "$(id)"}, {"name": "proba"}):
    ok(call("app_build", **bad)["isError"], f"отказ: {bad}")
get("/mac/done")
x = call("app_build", name="proba", version="1.2.3")
d = get("/mac/done")[0]
ok("«proba», версия 1.2.3" in d["text"] and "Папку меняли" in d["text"], d["text"])
sent = relay.mac["pending"][d["id"]]["ruki"]["args"]
os.utime(os.path.join(APP, "main.txt"), (time.time() + 60, time.time() + 60))
ok("меняли после" in pressed("app_build", **sent)["text"], "папку меняли после просьбы — отказ")
ok(not pressed("app_build", name="proba", version="1.2.3")["ok"], "без отметки времени — отказ")
time.sleep(1.1)
x = pressed("app_build", **{**sent, "stamp": str(r.app_changed("proba"))})
ok(x["ok"], x)
jid = x["text"].split("Задача ")[1].split(",")[0]
d = done_msg()
J = os.path.realpath(r.job_path(jid))
x = call("job_status", id=jid)["content"][0]["text"]
ok(d["ok"] and f"версия=1.2.3 дом={J}/home где={J}/src" in x, (d, x))
ok(sorted(os.listdir(J + "/out")) == ["Проба 1.2.3.dmg", "Проба.app"] and not os.path.exists(J + "/src"), "готовое — в out, копия убрана")
ok(os.listdir(os.path.join(APP, "dist")) == ["старое"] and not os.path.exists(os.path.join(APP, ".build/last.log")), "исходную папку не тронул")
# --- медиатека ---
x = json.loads(call("media_sql", sql="SELECT uuid\nFROM assets;", db="photos")["content"][0]["text"])
ok(x["argv"] == ["--photos", "sql", "SELECT uuid\nFROM assets;", "--db=photos"], x)
for bad in ("DELETE FROM assets", "SELECT 1; DROP TABLE assets", "SELECT " + "я" * 4000, "--db=photos", "ATTACH 'x' AS y"):
    ok(call("media_sql", sql=bad)["isError"], f"не SELECT: {bad[:30]}")
ok(call("media_sql", sql="SELECT 1", db="../x")["isError"], "база — только из двух")
call("media_sql", sql="SELECT 'искомое-имя'")
ok("искомое-имя" not in open(os.environ["RUKI_LOG"], encoding="utf-8").read(), "SQL в журнал не попадает")
r.state_save("prosby.json", {})
# --- одноразовые номера ---
def raw_run(**kw):
    return post(U + "/run", {"tool": "photos_favorite", "args": {"uuids": ids[0]}, "confirmed": True, **kw}, **{"X-Ruki-Key": BK})[1]
now = time.time()
ok(raw_run(id="m500", ts=now)["ok"], "первый раз — выполняется")
x = raw_run(id="m500", ts=now)
ok(not x["ok"] and "уже использовано" in x["text"], "повтор того же подтверждения — отказ")
ok(raw_run(id="m500", ts=now + 1)["ok"], "сервер перезапустили: тот же m500 с другим временем — новая задача")
for bad in ({}, {"id": "m501"}, {"ts": now}, {"id": "m501", "ts": now - 1801}, {"id": "m501", "ts": now + 900}, {"id": "", "ts": now},
            {"id": "m501", "ts": "сейчас"}, {"id": "m501", "ts": True}, {"id": 5, "ts": now}, {"id": "../m", "ts": now}):
    ok(not raw_run(**bad)["ok"], f"без номера, просроченное или из будущего — отказ: {bad}")
NOM = os.path.join(os.environ["RUKI_CONF"], "nomera.json")
ok("m500" in open(NOM).read() and oct(os.stat(NOM).st_mode)[-3:] == "600", "номера на диске и закрыты")
open(NOM, "w").write("{мусор")
ok("уже использовано" in raw_run(id="m500", ts=now)["text"], "список номеров испорчен — старые подтверждения не проходят")
time.sleep(0.01)
ok(raw_run(id="m502", ts=time.time())["ok"], "а новые — проходят")
# --- просьбы о кнопке: без повторов и не больше 10 в час ---
r.state_save("prosby.json", {})
get("/mac/done"), relay.mac["pending"].clear()
a = call("photos_favorite", uuids=ids[:1])["content"][0]["text"]
b = call("photos_favorite", uuids=ids[:1])["content"][0]["text"]
ok("пришла кнопка" in a and "уже ждёт кнопку" in b and len(relay.mac["pending"]) == 1, "одинаковая просьба — одна кнопка")
ok(raw_run(id="m503", ts=time.time())["ok"] is True, "нажали")
r.ask_done("photos_favorite", {"uuids": ids[:1]})
ok("пришла кнопка" in call("photos_favorite", uuids=ids[:1])["content"][0]["text"], "после нажатия можно просить снова")
for i in range(8):
    relay.mac["pending"].clear()
    ok(not call("photos_keyword_add", keyword=f"к{i}", uuids=ids[:1])["isError"], "до десяти — можно")
x = call("photos_keyword_add", keyword="к9", uuids=ids[:1])
ok(x["isError"] and "слишком много" in x["content"][0]["text"], "одиннадцатая за час — отказ")
relay.mac["pending"].clear()
x = rpc("tools/call", {"name": "photos_keyword_add", "arguments": {"keyword": "к9", "uuids": ids[:1]}}, **{"User-Agent": "claude/1"})[1]["result"]
ok(not x["isError"], "у другого источника свой счёт")
r.state_save("prosby.json", {"times": {f"и{i}": [time.time()] * 10 for i in range(3)}})
ok(call("photos_favorite", uuids=ids[1:2])["isError"], "и общий предел: сменой имени не обойти")
r.state_save("prosby.json", {})
# --- журнал и права файлов ---
call("photos_search", секрет="пароль-в-журнал")
LOG = open(os.environ["RUKI_LOG"], encoding="utf-8").read()
ok("пароль-в-журнал" not in LOG and "зн., sha" in LOG, "незнакомый аргумент в журнал не попадает")
ok(oct(os.stat(os.environ["RUKI_LOG"]).st_mode)[-3:] == "600", "журнал закрыт")
os.chmod(os.path.join(os.environ["RUKI_CONF"], "client.key"), 0o644)
r.key("client.key")
ok(oct(os.stat(os.path.join(os.environ["RUKI_CONF"], "client.key")).st_mode)[-3:] == "600", "открытый ключ закрывается сам")
ok(r.service_volume("Recovery") and r.service_volume("Preboot 1") and not r.service_volume("Медиатека"), "служебные тома не показываем")
# --- стоп-кран ---
get("/mac/done")
time.sleep(1.1)
j3 = job(30)
x = call("pause")
ok(not x["isError"] and "долгих задач: 1" in x["content"][0]["text"], x)
ok("остановлена" in done_msg()["text"], "долгая задача остановлена")
ok(oct(os.stat(r.PAUSE).st_mode)[-3:] == "600" and r.paused(), "пауза — файл: переживает перезапуск")
for t, a in (("photos_search", {}), ("app_open", {}), ("job_files", {"id": j3}), ("photos_favorite", {"uuids": ids[0]})):
    x = call(t, **a)
    ok(x["isError"] and "на паузе" in x["content"][0]["text"], f"{t} на паузе — отказ")
x = pressed("blender_render", file=blend)
ok(not x["ok"] and "на паузе" in x["text"] and not r.procs, "нажатая раньше кнопка на паузе не сработает")
ok("стоит с" in call("mini_status")["content"][0]["text"] and not call("job_status")["isError"], "состояние видно и на паузе")
x = call("resume")
ok("Ничего ещё не сделано" in x["content"][0]["text"] and r.paused(), "снять паузу — только кнопкой")
ok(pressed("resume")["ok"] and not r.paused(), "кнопка снимает паузу")
ok(call("resume")["isError"], "паузы нет — кнопку не просим")
ok("Пауза: нет" in call("mini_status")["content"][0]["text"], "паузы нет")
hs.shutdown(); hs.server_close()
ok("не отвечает" in m.ruki_run({"ruki": {"tool": "photos_check", "args": {}}})[1], "программа выключена — понятный ответ")
ok(sum('"tool"' in l for l in open(os.environ["RUKI_LOG"])) > 10, "журнал ведётся")
print(f"ок: {n} проверок")
