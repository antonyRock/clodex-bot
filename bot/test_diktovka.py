#!/usr/bin/env python3
"""Проверки службы «Диктовки Антон»: дневник (приём — diktovka.py, запись в файл — diktovka_diary.py) и выбор ИИ. Запуск: python3 bot/test_diktovka.py"""
import http.client, json, os, sys, tempfile, threading, time, unittest, urllib.error, urllib.request

T = tempfile.mkdtemp()
os.environ.update(CREDENTIALS_DIRECTORY=T, STATE_DIRECTORY=T, DIKTOVKA_SLOVAR=T + "/slovar.json", DIARY_BOX=T + "/diary", DIARY_OUT=T, DIARY_OWNER="Ивана")
open(T + "/diktovka.token", "w").write("k" * 20)
# Подставные программы: отвечают по тем же правилам, что настоящие claude и codex.
FAKE = """#!%s
import json, os, sys
if "app-server" in sys.argv:
    assert sys.argv[sys.argv.index("shell_tool") - 1] == "--disable" and os.environ["CODEX_HOME"].endswith("/codex") and "CLAUDE_CODE_OAUTH_TOKEN" not in os.environ
    say = lambda d: print(json.dumps(d), flush=True)
    for l in sys.stdin:
        d = json.loads(l); m = d["method"]
        if m == "thread/start":
            model = d["params"]["model"]; say({"id": d["id"], "result": {"thread": {"id": "t"}}})
        if m == "turn/start":
            t = d["params"]["input"][0]["text"]; bad = "ЛИМИТ" in t
            if "ФАЙЛ" in t: say({"method": "item/completed", "params": {"item": {"type": "commandExecution"}}})
            if "СПРОСИ" in t: say({"id": 90, "method": "item/commandExecution/requestApproval", "params": {}})
            say({"method": "item/completed", "params": {"item": {"type": "agentMessage", "text": " " + model + " " + d["params"]["effort"] + " "}}})
            say({"method": "turn/completed", "params": {"turn": {"status": "failed" if bad else "completed", "error": {"message": "You've hit your usage limit."} if bad else None}}})
else:
    sys.stdin.readline(); print(json.dumps({"type": "result", "result": sys.argv[sys.argv.index("--model") + 1]}), flush=True)
""" % sys.executable
open(T + "/fake", "w").write(FAKE); os.chmod(T + "/fake", 0o755)
os.environ.update(DIKTOVKA_AGENT_PORT="1", DIKTOVKA_CLAUDE=T + "/fake", DIKTOVKA_CODEX=T + "/fake", HOME=T, CLAUDE_CODE_OAUTH_TOKEN="x")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import diktovka as D, diktovka_diary as W

NOW = 1_798_050_000.0      # 2026-12-23 21:20 МСК
srv = D.ThreadingHTTPServer(("127.0.0.1", 0), D.H)
threading.Thread(target=srv.serve_forever, daemon=True).start()


def post(items, key="k" * 20, path="/diary"):
    r = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}{path}", data=json.dumps({"items": items}).encode(), headers={"Authorization": "Bearer " + key}, method="POST")
    try:
        return urllib.request.urlopen(r, timeout=10).status
    except urllib.error.HTTPError as e:
        return e.code


def ask(model=None, text="Привет", path="/run", method="POST"):
    b = json.dumps({"prompt": "Переведи", "text": text, "effort": "low", **({"model": model} if model else {})}).encode() if method == "POST" else None
    r = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}{path}", data=b, headers={"Authorization": "Bearer " + "k" * 20}, method=method)
    try:
        return json.loads(urllib.request.urlopen(r, timeout=20).read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read())


def item(n, **k):
    return {"id": f"item-{n:08}", "at": NOW, "kind": "dict", "app": "com.tencent.xin", "sure": True, "text": "Привет", "raw": "Привет", **k}


def book(m="2026-12"):
    p = f"{T}/{m} iPhone.md"
    return open(p, encoding="utf-8").read() if os.path.exists(p) else ""


def edit(n, name, src, out="x", prompt=""):
    return item(n, kind="edit", command=name, prompt=prompt, raw=src, text=out)


class Test(unittest.TestCase):
    def test_choice(self):
        login = T + "/codex/auth.json"
        self.assertEqual(ask(path="/ai", method="GET"), {"claude": True, "chatgpt": False, "agent": False})
        self.assertEqual(ask("sol"), {"error": "ChatGPT на сервере ещё не подключён"})
        self.assertEqual(ask(), {"text": "claude-sonnet-5-6"})
        os.makedirs(os.path.dirname(login), exist_ok=True); open(login, "w").write("{}")
        self.assertEqual(ask(path="/ai", method="GET"), {"claude": True, "chatgpt": True, "agent": False})
        for m, full in (("luna", "gpt-6-luna low"), ("sol", "gpt-6.2-sol low"), ("astra", "gpt-6.2-astra low"), ("haiku", "claude-haiku-5-5")):
            self.assertEqual(ask(m), {"text": full})
        self.assertEqual(ask("gpt"), {"error": "Сервер не знает такую модель или усилия"})
        self.assertEqual(ask("sol", "ЛИМИТ"), {"error": "Лимит подписки ChatGPT исчерпан"})
        for t in ("ФАЙЛ", "СПРОСИ"):      # вместо ответа взялся за действия
            self.assertEqual(ask("sol", t), {"error": "ChatGPT ответил ошибкой"})
        # Заранее запущен один ИИ, а спросили другой: отвечает тот, кого спросили.
        self.assertEqual(ask("astra", path="/warm"), {"ok": True})
        for _ in range(100):
            if D.spare: break
            time.sleep(0.02)
        pid = D.spare.p.pid
        self.assertEqual(ask("haiku"), {"text": "claude-haiku-5-5"})
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
        D.CODEX, real = T + "/нет", D.CODEX
        self.assertEqual(ask("sol"), {"error": "ChatGPT на сервере не запустился"}); D.CODEX = real

    def test_refuses(self):
        self.assertEqual(post([item(1)], key="чужой".encode().hex()), 401)
        for bad in ([], [item(1)] * 51, [item(1, id="../../etc")], [item(1, at=0)], [item(1, at=True)], [item(1, at=float("nan"))], [item(1, kind="x")], [item(1, text="  ")], [item(1, text=5)],
                    [item(1, text="я" * 30_001)], ["строка"], {"a": 1}):
            self.assertEqual(post(bad), 400, str(bad)[:80])
        c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=10)      # тело не шлём: сервер отказывает по длине
        c.putrequest("POST", "/diary"); c.putheader("Authorization", "Bearer " + "k" * 20); c.putheader("Content-Length", str(D.MAX_DIARY + 1)); c.endheaders()
        self.assertEqual(c.getresponse().status, 413)
        self.assertFalse(os.path.exists(T + "/diary") and os.listdir(T + "/diary"))

    def test_writes_once(self):
        self.assertEqual(post([item(10, text="Первая"), item(11, text="Вторая", raw="Ну вторая", app="", sure=False)]), 200)
        self.assertEqual(post([item(10, text="Первая")]), 200)      # телефон не дождался ответа и повторил
        W.main()
        self.assertEqual(post([item(10, text="Первая")]), 200)
        W.main()
        b = book()
        self.assertEqual((b.count("> Первая"), b.count("> Вторая"), b.count("# Диктовки с iPhone")), (1, 1, 1))
        self.assertIn("· iPhone · WeChat (`com.tencent.xin`)", b)
        self.assertIn("программа неизвестна", b)
        self.assertIn("распознано до чистки: «Ну вторая»", b)
        self.assertEqual(os.listdir(T + "/diary"), [])

    def test_author(self):
        for name, src, prompt, want in (("На русский", "我们没有问题", "", "ВХОДЯЩЕЕ"), ("На русский", "Это мой русский текст про NFC", "", "чужим его не считать"), ("На китайский", "Привет", "", "ИСХОДЯЩЕЕ: перевод текста Ивана на китайский"),
                                        ("На английский", "Привет", "", "на английский"), ("Почистить", "Ну привет", "Исправь, не переводи", "правка текста Ивана"), ("Для вендора", "Привет", "Переведи на китайский", "на китайский"), ("Переведи", "Hi", "", "язык в команде не назван")):
            self.assertIn(want, W.kind(edit(1, name, src, prompt=prompt)), name)

    def test_late_months_and_layout(self):
        self.assertIn("пришло на сервер: 2026-12-24", W.entry({**item(1), "got": NOW + 86_400, "mark": "Прервана", "command": "", "prompt": ""}))
        self.assertNotIn("пришло", W.entry({**item(1), "got": NOW + 60, "mark": "", "command": "", "prompt": ""}))
        e = W.entry({**edit(1, "a`b\n## Подделка", "раз\n\n## два"), "got": NOW, "mark": ""})
        self.assertEqual([x for x in e.splitlines() if x.startswith("#")], ["## 2026-12-23 21:20 · iPhone · WeChat (`com.tencent.xin`)"])
        jan = 1_798_750_800.0 + 60      # 2027-01-01 00:01 МСК, на сервере по UTC ещё декабрь
        D.time.time, real = (lambda: jan + 5), D.time.time
        try:
            D.diary([item(30, at=jan, text="Новый год")])
        finally:
            D.time.time = real
        W.main()
        self.assertIn("## 2027-01-01 00:01", book("2027-01"))

    def test_broken_parcel_and_folder(self):
        os.makedirs(T + "/diary", exist_ok=True)
        open(T + "/diary/1.json", "w").write("{ мусор")
        os.symlink("/etc/hosts", T + "/diary/2.json")
        self.assertEqual(post([item(40, text="После мусора")]), 200)
        W.OUT, real = T + "/нет", W.OUT
        with self.assertRaises(OSError):
            W.main()
        W.OUT = real
        self.assertEqual(len(os.listdir(T + "/diary")), 1)      # папка пропала — запись ждёт
        W.main()
        self.assertIn("> После мусора", book())
        self.assertEqual(sorted(os.listdir(T + "/bad")), ["1.json", "2.json"])


if __name__ == "__main__":
    unittest.main()
