#!/usr/bin/env python3
"""Mac-помощник: не ходит через системный прокси VPN (С-308), движок и коннектор «Руки mini» в задаче (С-314),
суточное обновление Claude Code через сервер (2026-12-31).
Всё внешнее — подменное: HOME временный, вместо Claude и «Рук mini» — заглушки. Запуск: python3 bot/test_mac_agent.py"""
import http.server, json, os, stat, sys, tempfile, threading, urllib.request

tmp = tempfile.mkdtemp()
os.environ["HOME"] = os.environ["TMPDIR"] = tmp

for v in ("no_proxy", "NO_PROXY"):
    os.environ.pop(v, None)
for v in ("http_proxy", "https_proxy"):
    os.environ[v] = "http://127.0.0.1:9"      # прокси, которого уже нет


KEY, TOOLS, got = "k" * 48, ["mini_status", "browser_read", "browser_commit"], []


class H(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        got.append((self.path, self.headers.get("Authorization"), self.rfile.read(int(self.headers["Content-Length"]))))
        good = self.path == "/mcp" and self.headers.get("Authorization") == "Bearer " + KEY
        b = json.dumps({"result": {"tools": [{"name": n} for n in TOOLS]}}).encode() if good else b"{}"
        self.send_response(200 if good else 401)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        self.send_response(204)
        self.end_headers()

    def log_message(self, *a):
        pass


srv = http.server.HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{srv.server_port}/"
try:
    urllib.request.build_opener().open(url, timeout=5)
    sys.exit("проверка негодная: мёртвый прокси не мешает")
except OSError:
    pass
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "mac"))
os.environ["RUKI_URL"] = url + "run"
import mac_agent as m  # noqa: E402
assert urllib.request.urlopen(url, timeout=5).status == 204
n = 2


def ok(cond, what=""):
    global n
    assert cond, what
    n += 1


# --- задача нейросети: коннектор и движок ---
runs = []


class P:
    returncode, stderr = 0, ""
    stdout = json.dumps({"result": "Готово", "is_error": False})


def claude(cmd, **kw):
    conf = cmd[cmd.index("--mcp-config") + 1] if "--mcp-config" in cmd else ""
    runs.append({"cmd": cmd, "conf": conf, "mode": stat.S_IMODE(os.stat(conf).st_mode) if conf else 0,
                 "json": json.load(open(conf)) if conf else None, "env": kw.get("env", {})})
    if fail:
        raise fail[0]
    return P()


fail = []
m.claude_bin, m.yandex_open, m.chrome_open, m.chrome_close = lambda: "/bin/claude", lambda: True, lambda: False, lambda: None
m.proxy_start = lambda: 0
real, m.subprocess.run = m.subprocess.run, claude


def task(confirmed=False):
    runs.clear()
    r = m.run_task("что нового", confirmed=confirmed)
    c = runs[0]["cmd"] if runs else []
    i, j = (c.index("--allowedTools"), c.index("--disallowedTools")) if c else (0, 0)
    return r, c[i + 1:j], c[j + 1:], (c[c.index("--append-system-prompt") + 1] if c else "")


r, yes, no, system = task()                      # ключа «Рук mini» нет — всё как раньше, никуда не стучимся
ok(r == (True, "Готово", []) and not got, r)
ok("mcp__chrome-agent__click" in yes and "mcp__yandex-agent__click" in yes and not any("mini-mcp" in x for x in yes), yes)
ok("--mcp-config" not in runs[0]["cmd"] and "--model" not in runs[0]["cmd"] and "--effort" not in runs[0]["cmd"] and "mini-mcp" not in system)
os.makedirs(tmp + "/.config/ruki-mini")
open(tmp + "/.config/ruki-mini/client.key", "w").write("чужой" + "\n")
ok("mcp__chrome-agent__click" in task()[1], "ключ не подошёл — как раньше")
open(tmp + "/.config/ruki-mini/client.key", "w").write(KEY + "\n")
r, yes, no, system = task()                      # «узнать»: браузер только через «Руки mini»
ok(r[0] and {"mcp__mini-mcp__" + x for x in TOOLS} <= set(yes) and not any("chrome-agent" in x or "yandex-agent" in x for x in yes), yes)
ok({"mcp__chrome-agent", "mcp__yandex-agent"} <= set(no) and "mcp__mini-mcp__browser_*" in system, "прямые инструменты закрыты и подсказка об этом")
ok(system.endswith(m.MODE_ASK), "режим задачи — последним словом")
x = runs[0]
ok(x["mode"] == 0o600 and x["json"]["mcpServers"]["mini-mcp"] == {"type": "http", "url": url + "mcp", "headers": {"Authorization": "Bearer " + KEY}}, x)
ok(not any(KEY in a for a in x["cmd"]) and not any(KEY in v for v in x["env"].values()), "ключа нет ни в командной строке, ни в окружении")
ok(x["cmd"][x["cmd"].index("--mcp-config") + 2].startswith("--"), "после файла — следующий флаг, а не ещё один файл")
ok(not os.path.exists(x["conf"]), "файл с ключом удалён")
r, yes, no, system = task(confirmed=True)        # «выполнить» — как сейчас, плюс коннектор
ok("mcp__chrome-agent__click" in yes and "mcp__yandex-agent__click" in yes and "mcp__mini-mcp__browser_read" in yes and "mcp__chrome-agent" not in no, yes)
ok("БРАУЗЕР В ЭТОЙ ЗАДАЧЕ" not in system and system.endswith(m.MODE_DO))
for e in (m.subprocess.TimeoutExpired("claude", 1), RuntimeError("сбой")):
    fail[:] = [e]
    try:
        ok("дольше 15 минут" in task()[0][1])
    except RuntimeError:
        pass
    ok(runs[0]["conf"] and not os.path.exists(runs[0]["conf"]), "файл с ключом удалён и после сбоя")
fail.clear()
TOOLS[:] = ["mini_status"]                       # прежняя версия без browser_*
ok("mcp__chrome-agent__click" in task()[1] and "mcp__mini-mcp__mini_status" in task()[1], "нет browser_* — браузер как раньше")
TOOLS[:] = ["browser_read", "x) Bash(rm"]
ok(not any("Bash(rm" in x for x in task()[1]), "странное имя инструмента в разрешения не попадёт")
TOOLS[:] = ["browser_read"]
os.environ.update(MAC_MODEL="opus", MAC_EFFORT="high")
c = (task(), runs[0]["cmd"])[1]
ok(c[c.index("--model") + 1] == "opus" and c[c.index("--effort") + 1] == "high", c)
os.environ.update(MAC_MODEL="--dangerously-skip-permissions", MAC_EFFORT="high; rm")
c = (task(), runs[0]["cmd"])[1]
ok("--model" not in c and "--effort" not in c and "--dangerously-skip-permissions" not in c, "лишний флаг через настройку не пройдёт")
srv.shutdown(), srv.server_close()
ok("mcp__chrome-agent__click" in task()[1] and "--mcp-config" not in runs[0]["cmd"], "«Руки mini» не отвечают — как раньше")
open(tmp + "/.config/ruki-mini/pauza.json", "w").write("{}")
r = task(confirmed=True)
ok(not r[0][0] and "пауза" in r[0][1] and not runs, "на паузе нейросеть не запускается")

# --- суточное обновление Claude Code: через посредник, в фоне, только на постоянной службе ---
calls, logs, ver, code = [], [], ["2.1.1"], [0]


class V:
    def __init__(self, out, rc=0, err=""):
        self.stdout, self.returncode, self.stderr = out, rc, err


def cli(cmd, **kw):
    if cmd[1] == "--version":
        return V(ver[0] + " (Claude Code)")
    calls.append((cmd, kw["env"]))
    if code[0]:
        return V("", code[0], "403 Forbidden")
    ver[0] = "2.1.2"
    return V("Successfully updated")


def due():
    t = m.update_claude_due()
    if t:
        t.join(10)
    return bool(t)


def mark(shift):
    json.dump({"next": m.time.time() + shift}, open(m.CLAUDE_MARK, "w"))


def left():
    return json.load(open(m.CLAUDE_MARK))["next"] - m.time.time()


m.subprocess.run, m.log = cli, lambda *a: logs.append(" ".join(map(str, a)))
m.proxy_start, m.proxy_probe = lambda: 5555, lambda: ""
os.environ.pop("XPC_SERVICE_NAME", None)
os.environ["MAC_ALWAYS"] = "1"
ok(not due() and not calls, "Claude Code отдельно не поставлен — ничего не делаем")
os.makedirs(os.path.dirname(m.CLAUDE_CLI))
open(m.CLAUDE_CLI, "w").close()
os.chmod(m.CLAUDE_CLI, 0o755)
os.environ["MAC_ALWAYS"] = "0"
ok(not due() and not calls, "не постоянная служба — не обновляем")
os.environ["MAC_ALWAYS"] = "1"
ok(due() and calls[0][0] == [m.CLAUDE_CLI, "update"], calls)
ok(calls[0][1]["HTTPS_PROXY"] == "http://127.0.0.1:5555" and "http_proxy" not in calls[0][1], "через посредник, чужой прокси убран")
ok("2.1.1 → 2.1.2" in logs[-1] and 23 * 3600 < left() <= 24 * 3600, logs)
ok(not due() and len(calls) == 1, "в те же сутки второй раз — нет")
mark(-1)
ok(due() and "свежий, 2.1.2" in logs[-1], logs)
mark(-1)
code[0] = 1
ok(due() and "403 Forbidden" in logs[-1] and 2 * 3600 < left() <= 3 * 3600, "не вышло — причина в журнале, повтор через 3 часа")
mark(90 * 24 * 3600)
ok(due(), "срок в далёком будущем — не ждём")
open(m.CLAUDE_MARK, "w").write("мусор")
m.proxy_probe = lambda: "сервер ответил 502"
ok(due() and "HTTPS_PROXY" not in calls[-1][1] and "502" in logs[-1], "сервер не пустил — напрямую, и это видно в журнале")
mark(-1)
with m.claude_updating:
    k = len(calls)
    ok(not due() and len(calls) == k, "уже идёт — второе не запускаем")
ok(not m.claude_updating.locked(), "замок снят")
m.subprocess.run = real
print(f"ок: {n} проверок")
