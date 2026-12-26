#!/usr/bin/env python3
"""Проверки бота поддержки без сети и без Claude. Запуск: python3 bot/test_podderzhka.py"""
import json, os, sys, tempfile, time, types, unittest

T = tempfile.mkdtemp()
os.environ.update(SUPPORT_OWNER="1", STATE_DIRECTORY=T, CREDENTIALS_DIRECTORY=T, SUPPORT_BOX=T + "/zadachi", SUPPORT_DONE=T + "/zadachi-itog")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import podderzhka as P, podderzhka_task as K

REAL_ASK = P.ask
GOOD = {"vyvod": "ispravit", "prichina": "Запись обрывается", "srochnost": "сегодня", "pohozhie": "1, 2", "otvet": "Исправлю", "zadacha": "Исправить · обрыв записи"}


class Test(unittest.TestCase):
    def setUp(self):
        P.B = P.fresh()
        self.out, self.mid, self.down = [], 100, False
        self.answer = dict(GOOD)
        P.api = self.api
        P.ask = self.ask
        while not P.jobs.empty():
            P.jobs.get()

    def api(self, method, limit=20, **d):
        if self.down and d.get("chat_id") == 1:
            raise P.TgError("403")
        self.mid += 1
        self.out.append((method, d))
        return {"message_id": self.mid}

    def ask(self, n):
        if isinstance(self.answer, Exception):
            raise self.answer
        return P.check(json.dumps(self.answer, ensure_ascii=False))

    def msg(self, uid, text=None, **k):
        self.mid += 1
        d = {"message_id": self.mid, "chat": {"id": uid, "type": k.pop("chat", "private")}, "from": {"id": uid, "first_name": k.pop("name", "Аня <b>"), "username": "anya"}, **k}
        if text is not None:
            d["text"] = text
        P.handle({"message": d})
        return self.mid

    def tap(self, uid, data):
        P.handle({"callback_query": {"id": "c", "from": {"id": uid, "first_name": "Аня"}, "data": data, "message": {"message_id": 5}}})

    def wait(self):
        for r in P.B["reports"].values():
            r["due"] = 0
        P.tick()
        while not P.jobs.empty():
            P.work_one(P.jobs.get())

    def to(self, uid, method="sendMessage"):
        return [d.get("text", "") for m, d in self.out if m == method and d.get("chat_id") == uid]

    def card(self):
        return [d for m, d in self.out if m in ("sendMessage", "editMessageText") and d.get("chat_id") == 1][-1]

    def buttons(self):
        return [b["text"] for row in self.card()["reply_markup"]["inline_keyboard"] for b in row]

    def report(self, uid=7, text="Обрывается", start="/start p_0-1-79_27-2-1_Mac17-4_32_MacBook-Air"):
        self.msg(uid, start)
        self.msg(uid, text)
        self.wait()

    def test_link(self):
        k, a = P.parse_start("p_0-1-79_27-2-1_Mac17-4_32_MacBook-Air")
        self.assertEqual((k, P.about(a)), ("p", "0.1.79 · macOS 27.2.1 · MacBook Air, 32 ГБ"))
        self.assertEqual(P.parse_start("i_0-1-79_27-2_Mac17-4_16")[1]["hw"], "Mac17,4")
        self.assertEqual(P.about(P.parse_start("i_0-1-79_27-2_Mac17-4_16")[1]), "0.1.79 · macOS 27.2 · Mac17,4, 16 ГБ")
        for bad in ("", "x_1-2", "p", "p_<b>_1", "p_" + "9" * 60, "i_1-2-3_<i>_../..__"):
            k, a = P.parse_start(bad)
            self.assertNotIn("<", P.about(a), bad)
        self.assertLessEqual(len("p_0-1-179_27-12-11_MacBookPro18-13_128_MacBook-Pro"), 64)

    def test_programs(self):
        k, a = P.parse_start("i_clodex_0-9-104_27-2-1_1-107-0")
        self.assertEqual((k, P.program(a)[1], P.about(a)), ("i", "Clodex", "0.9.104 · VS Code 1.107.0 · macOS 27.2.1"))
        self.assertEqual(P.parse_start("p_clodex_0-9-104")[1], {"prog": "clodex", "v": "0.9.104"}); self.assertEqual(P.parse_start("p_clodex")[1], {})
        self.assertEqual(P.program(P.parse_start("p_0-1-79_27-2")[1])[1], "Диктовка Антон")      # ссылки выпущенных версий
        self.assertEqual(P.program({"v": "0.1.79"})[1], "Диктовка Антон"); self.assertEqual(P.program({}), ("", ""))
        self.report(start="/start p_clodex_0-9-104_27-2-1_1-107-0")
        self.assertIn("поддержка программы «Clodex»", "".join(self.to(7))); self.assertNotIn("Контакты", "".join(self.to(7)))
        self.assertIn("Проблема №1 · Clodex", self.card()["text"]); self.assertIn("VS Code 1.107.0", self.card()["text"])
        self.tap(1, "o:task:1"); got = []
        K.main(lambda t, s, **k: got.append((s, k["project"])) or "✅ Добавлено"); self.assertEqual(got, [("система", "chats")]); P.tasks_back()

    def test_program_asked(self):
        self.msg(7, "/start"); self.assertIn("О какой программе", self.to(7)[-1])
        self.tap(7, "a:clodex"); self.tap(7, "k:p"); self.assertIn("Чужую переписку", self.to(7)[-1])
        self.msg(7, "Не открывается"); self.wait(); self.assertIn("Проблема №1 · Clodex", self.card()["text"])
        self.tap(7, "a:nope"); self.assertEqual(P.B["users"]["7"]["app"], {"prog": "clodex"})
        self.msg(8, "Привет, сломалось"); self.tap(8, "a:doctor"); self.wait(); self.assertIn("№2 · Доктор Антон", self.card()["text"])
        self.msg(9, "Сломалось"); self.wait(); self.assertIn("программа не названа", self.card()["text"])

    def test_claude_sees_one_program(self):
        """Claude получает папку с кодом только той программы, о которой отзыв, и прошлые отзывы о ней же."""
        seen = []
        def run(cmd, input="", **k):
            seen.append((cmd, input)); return types.SimpleNamespace(stdout=json.dumps({"result": json.dumps(GOOD)}))
        real, P.subprocess.run = P.subprocess.run, run
        try:
            app = {"clodex": {"prog": "clodex", "v": "0.9.104"}, "diktovka": {"v": "0.1.79"}, "": {}}
            P.B["reports"] = {str(i): {"uid": 7, "kind": "p", "app": a, "texts": ["слова " + k], "files": []} for i, (k, a) in enumerate(app.items(), 1)}
            for i, k in enumerate(app, 1):
                REAL_ASK(str(i)); cmd, q = seen[-1]; line = " ".join(cmd); d = os.path.join(P.CODE, k) if k else P.CODE
                self.assertIn(f"Read(/{d}/**)", cmd); self.assertEqual(cmd[cmd.index("--add-dir") + 1], d); self.assertNotIn("{code}", line); self.assertNotIn("{what}", line)
                self.assertNotIn("слова", q.split("ПРОШЛЫЕ ОТЗЫВЫ")[1])
            self.assertIn("«Clodex»", " ".join(seen[0][0])); self.assertIn("Clodex, 0.9.104", seen[0][1])
        finally:
            P.subprocess.run = real

    def test_whole_way(self):
        self.msg(7, "/start p_0-1-79_27-2-1_Mac17-4_32_MacBook-Air")
        self.assertIn("Что случилось", self.to(7)[-1]); self.assertIn("0.1.79", self.to(7)[-1])
        self.msg(7, "Обрывается <script>")
        self.msg(7, document={"file_id": "F", "file_name": "Журнал.txt", "file_size": 100})
        self.assertEqual(sum("Принял" in t for t in self.to(7)), 1)
        self.assertEqual(self.to(1), [])      # пока пишет — владельца не дёргаем
        self.wait()
        self.assertEqual(len(P.B["reports"]), 1)
        c = self.card()["text"]
        self.assertIn("Вывод: исправить", c); self.assertIn("&lt;script&gt;", c); self.assertIn("Аня &lt;b&gt;", c); self.assertIn("№1, №2", c)
        self.assertEqual(len([1 for m, _ in self.out if m == "copyMessage"]), 1)
        self.tap(1, "o:send:1")
        self.assertIn("Исправлю", self.to(7)[-1]); n = len(self.to(7))
        self.tap(1, "o:send:1")
        self.assertEqual(len(self.to(7)), n)      # второе нажатие не шлёт
        self.assertNotIn("Отправить ответ", self.buttons())
        self.tap(7, "u:net:1")
        self.assertIn("не помогло", self.to(1)[-1])

    def test_strangers_cannot_press(self):
        self.report(); before = json.dumps(P.B, sort_keys=True)
        for d in ("o:send:1", "o:no:1", "o:task:1", "o:edit:1", "o:run:1", "u:da:1", "", "o:send", "x:y:z"):
            self.tap(8, d)
        self.assertEqual(json.dumps(P.B, sort_keys=True), before)

    def test_edit_and_reply(self):
        self.report()
        self.tap(1, "o:edit:1"); self.msg(1, "Своими словами")
        self.assertIn("Своими словами", self.to(7)[-1]); self.assertIsNone(P.B["edit"])
        self.msg(1, "Ещё", reply_to_message={"message_id": P.B["reports"]["1"]["card"]})
        self.assertIn("Ещё", self.to(7)[-1])

    def test_owner_tries_himself(self):
        self.report(uid=1)
        self.assertEqual(P.B["reports"]["1"]["uid"], 1)

    def test_followup(self):
        self.report(); self.msg(7, "И ещё вот")
        self.assertEqual(len(P.B["reports"]), 1); self.assertIn("И ещё вот", self.card()["text"]); self.assertEqual(self.buttons(), ["🔍 Разобрать ещё раз"])
        self.msg(7, "/start i_0-1-79"); self.msg(7, "Новая идея"); self.wait()
        self.assertEqual([r["kind"] for r in P.B["reports"].values()], ["p", "i"])

    def test_no_kind(self):
        self.msg(7, "Привет, сломалось"); self.tap(7, "k:p"); self.wait()
        self.assertIn("Проблема №1", self.card()["text"])

    def test_day_limit(self):
        for u in range(10, 10 + P.RUNS + 1):
            self.report(uid=u)
        self.assertIn("по кнопке", self.card()["text"]); self.assertIn("🔍 Разобрать", self.buttons()); self.assertEqual(P.B["runs"][P.day()], P.RUNS)
        n = str(P.RUNS + 1); self.tap(1, "o:run:" + n); self.wait()
        self.assertIn("Вывод", self.card()["text"])

    def test_flood(self):
        for _ in range(P.PER_HOUR + 5):
            self.msg(7, "а")
        self.assertEqual(sum("слишком много" in t for t in self.to(7)), 1)
        P.B["reports"] = {str(i): {"uid": i + 100, "at": time.time(), "last": time.time(), "st": "zhdet"} for i in range(P.PER_DAY)}
        self.msg(9, "новый"); self.assertIn("не сохранил", self.to(9)[-1])

    def test_claude_fails(self):
        self.answer = ValueError("лимит подписки Claude исчерпан"); self.report()
        self.assertIn("лимит подписки", self.card()["text"]); self.assertIn("🔍 Разобрать", self.buttons()); self.assertIn("Ответить", self.buttons())

    def test_owner_not_started(self):
        self.down = True; self.report()
        self.assertEqual(P.B["reports"]["1"]["st"], "sobiraet"); self.assertEqual(P.B["runs"][P.day()], 0)
        self.down = False; self.wait(); self.assertIn("Вывод", self.card()["text"])

    def test_check(self):
        for bad in ("", "нет", "{}", '{"vyvod":"x","prichina":"y"}', json.dumps({**GOOD, "otvet": "sk-ant-oat01-abc"}), json.dumps({**GOOD, "otvet": "12345678:" + "A" * 35})):
            self.assertRaises(ValueError, P.check, bad)
        self.assertEqual(P.check("Вот:\n```json\n" + json.dumps(GOOD) + "\n```")["vyvod"], "ispravit")

    def test_task(self):
        self.report(); self.tap(1, "o:task:1"); self.tap(1, "o:task:1")
        os.symlink("/etc/passwd", T + "/zadachi/9.json"); open(T + "/zadachi/../2", "w").close(); open(T + "/zadachi/x.json", "w").close()
        got = []
        def add(title, sphere, **k):
            got.append((title, sphere, k["project"])); return "✅ Добавлено дело: Исправить\n(пульты)"
        K.main(add)
        self.assertEqual(got, [("Исправить обрыв записи", "личные", "voice")]); self.assertEqual(os.listdir(T + "/zadachi"), [])
        P.tasks_back(); self.assertIn("Добавлено дело", self.card()["text"]); self.assertNotIn("Поставить задачу", self.buttons())
        P.B["reports"]["1"]["task"] = False; self.tap(1, "o:task:1")
        def no(*a, **k): raise RuntimeError("Похожее открытое дело уже есть")
        K.main(no); P.tasks_back(); self.assertIn("не встала: Похожее", self.card()["text"]); self.assertIn("Поставить задачу", self.buttons())

    def test_restart_and_sweep(self):
        self.report(); P.save(); b = P.load(); self.assertEqual(b["reports"], P.B["reports"])
        P.B["reports"]["1"]["last"] = P.B["users"]["7"]["seen"] = 0; P.sweep()
        self.assertEqual((P.B["reports"], P.B["cards"], P.B["users"]), ({}, {}, {}))

    def test_groups_and_junk(self):
        self.msg(7, "в группе", chat="group"); P.handle({"edited_message": {}}); self.msg(7, sticker={"file_id": "x"})
        self.assertEqual(P.B["reports"], {})

    def test_long_card(self):
        self.answer = {**GOOD, "prichina": "<" * 5000, "otvet": "&" * 5000}; self.report(text="я" * 4000)
        import html; self.assertLess(len(html.unescape(self.card()["text"])), 4096)


if __name__ == "__main__":
    unittest.main()
