#!/usr/bin/env python3
"""Проверки дневника диктовок с iPhone: приём (diktovka.py) и запись в файл (diktovka_diary.py). Запуск: python3 bot/test_diktovka.py"""
import http.client, json, os, sys, tempfile, threading, time, unittest, urllib.error, urllib.request

T = tempfile.mkdtemp()
os.environ.update(CREDENTIALS_DIRECTORY=T, STATE_DIRECTORY=T, DIKTOVKA_SLOVAR=T + "/slovar.json", DIARY_BOX=T + "/diary", DIARY_OUT=T, DIARY_OWNER="Ивана")
open(T + "/diktovka.token", "w").write("k" * 20)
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


def item(n, **k):
    return {"id": f"item-{n:08}", "at": NOW, "kind": "dict", "app": "com.tencent.xin", "sure": True, "text": "Привет", "raw": "Привет", **k}


def book(m="2026-12"):
    p = f"{T}/{m} iPhone.md"
    return open(p, encoding="utf-8").read() if os.path.exists(p) else ""


def edit(n, name, src, out="x", prompt=""):
    return item(n, kind="edit", command=name, prompt=prompt, raw=src, text=out)


class Test(unittest.TestCase):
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
