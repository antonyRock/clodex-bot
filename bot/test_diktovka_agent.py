#!/usr/bin/env python3
"""Проверки кнопки «Агент» (diktovka_agent.py). Запуск: python3 bot/test_diktovka_agent.py"""
import json, os, sys, tempfile, threading, time, unittest, urllib.error, urllib.request, uuid

T = tempfile.mkdtemp()
os.environ.update(CREDENTIALS_DIRECTORY=T, STATE_DIRECTORY=T, HOME=T, DIKTOVKA_AGENT_WORKDIR=T + "/base", DIKTOVKA_CLAUDE=T + "/fake")
open(T + "/diktovka.token", "w").write("k" * 20)
# Подставной Claude: записывает, с чем его запустили, и отвечает по вопросу.
FAKE = """#!%s
import json, os, sys, time
q = sys.stdin.read(); open(os.environ["HOME"] + "/runs", "a").write(json.dumps([sys.argv[1:], q], ensure_ascii=False) + "\\n")
if "ДОЛГО" in q: time.sleep(1.5)
if "МУСОР" in q: print("не json"); sys.exit()
r = "You've hit your usage limit" if "ЛИМИТ" in q else "sk-ant-abc" if "КЛЮЧ" in q else "" if "ПУСТО" in q else "ЗАМЕТКА: в базе этого нет" if "НЕТ" in q else "Едут.\\n\\n---\\n**ЗАМЕТКА:** Иванов в базе\\nдругой" if "ИВАНОВ" in q else " Образцы приедут в пятницу. "
print(json.dumps({"type": "result", "is_error": "ЛИМИТ" in q, "result": r}, ensure_ascii=False))
""" % sys.executable
open(T + "/fake", "w").write(FAKE); os.chmod(T + "/fake", 0o755)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import diktovka_agent as A

srv = A.ThreadingHTTPServer(("127.0.0.1", 0), A.H)
threading.Thread(target=srv.serve_forever, daemon=True).start()


def call(path, body=None, key="k" * 20):
    r = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}{path}", data=None if body is None else json.dumps(body).encode(), headers={"Authorization": "Bearer " + key})
    try:
        a = urllib.request.urlopen(r, timeout=30)
        return a.status, json.loads(a.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def go(q, **k):
    n = str(uuid.uuid4())
    return n, call("/agent", {"id": n, "ask": q, **k})


def runs():
    with open(T + "/runs", encoding="utf-8") as f:
        return [json.loads(x) for x in f]


class Agent(unittest.TestCase):
    def test_answer(self):
        n, r = go("Когда образцы?")
        self.assertEqual(r, (202, {"state": "work"}))
        self.assertEqual(call("/agent/" + n), (200, {"state": "done", "text": "Образцы приедут в пятницу."}))
        self.assertEqual(call("/agent/" + n)[1]["state"], "done", "ответ можно забрать ещё раз")

    def test_note_apart(self):
        n, _ = go("ИВАНОВ")
        self.assertEqual(call("/agent/" + n)[1], {"state": "done", "text": "Едут.", "note": "Иванов в базе другой"})
        self.assertEqual(A.split("Моя заметка: не служебная"), ("Моя заметка: не служебная", ""))

    def test_same_number_runs_once(self):
        n, _ = go("ДОЛГО одно")
        self.assertEqual(call("/agent", {"id": n, "ask": "ДОЛГО одно"})[0], 202)
        self.assertEqual(call("/agent/" + n)[1]["state"], "done")
        self.assertEqual(sum("ДОЛГО одно" in q for _, q in runs()), 1)

    def test_hold(self):
        n, _ = go("ДОЛГО два")
        self.assertEqual(A.look(n, 0.05), {"state": "work"})
        self.assertEqual(call("/agent/" + n)[1]["state"], "done")

    def test_fails(self):
        for q, why in (("ЛИМИТ", "Лимит подписки"), ("КЛЮЧ", "похожее на ключ"), ("ПУСТО", "пустой ответ"), ("НЕТ", "в базе этого нет"), ("МУСОР", "не запустился")):
            r = call("/agent/" + go(q)[0])[1]
            self.assertEqual(r["state"], "fail"); self.assertIn(why, r["error"]); self.assertNotIn("sk-ant", json.dumps(r))

    def test_read_only(self):
        n, _ = go("Права?", model="haiku", effort="low"); call("/agent/" + n)
        a = next(a for a, q in runs() if "Права?" in q)
        self.assertEqual(a[a.index("--tools") + 1], "Read,Grep,Glob")
        self.assertEqual((a[a.index("--permission-mode") + 1], a[a.index("--setting-sources") + 1], a[a.index("--effort") + 1]), ("dontAsk", "", "low"))
        self.assertIn("haiku", a[a.index("--model") + 1]); self.assertIn("--strict-mcp-config", a)
        ok, no = a[a.index("--allowedTools") + 1:a.index("--disallowedTools")], a[a.index("--disallowedTools") + 1:a.index("--add-dir")]
        self.assertTrue(all(x.startswith(f"Read(/{T}/base/0") for x in ok)); self.assertTrue(any("Доступы" in x for x in no) and any("13_Оцифрованные" in x for x in no) and "Read(//proc/**)" in no)
        self.assertNotIn("Права?", " ".join(a), "вопрос виден в списке процессов")

    def test_usual_is_owners_choice(self):
        n, _ = go("Обычный"); call("/agent/" + n); a = next(a for a, q in runs() if "Обычный" in q)
        self.assertIn("opus", a[a.index("--model") + 1]); self.assertEqual(a[a.index("--effort") + 1], "high")

    def test_bad_requests(self):
        self.assertEqual(call("/agent", {"id": str(uuid.uuid4()), "ask": "x"}, key="чужой".encode().hex())[0], 401)
        self.assertEqual(call("/agent/" + str(uuid.uuid4()), key="no")[0], 401)
        self.assertEqual(call("/agent/" + str(uuid.uuid4()))[0], 404)
        self.assertEqual(call("/agent/../slovar")[0], 404); self.assertEqual(call("/run", {"x": 1})[0], 404)
        for b in ({"id": "1", "ask": "x"}, {"ask": "x"}, {"id": str(uuid.uuid4()), "ask": 5}, [], {"id": str(uuid.uuid4()), "ask": "x", "model": "sol"}, {"id": str(uuid.uuid4()), "ask": " "}):
            self.assertEqual(call("/agent", b)[0], 400, b)
        self.assertEqual(call("/agent", {"id": str(uuid.uuid4()), "ask": "x" * 4001})[0], 413)

    def test_queue_limit(self):
        got = [go(f"ДОЛГО очередь {i}") for i in range(A.MAX_JOBS + 1)]
        self.assertEqual([r[0] for _, r in got], [202] * A.MAX_JOBS + [429])
        for n, _ in got[:-1]:
            self.assertEqual(call("/agent/" + n)[1]["state"], "done")

    def test_forgets(self):
        n, _ = go("Старый"); call("/agent/" + n)
        with A.change:
            A.jobs[n] = (A.jobs[n][0], time.monotonic() - A.KEEP - 1)
        go("Новый"); self.assertEqual(call("/agent/" + n)[0], 404)


if __name__ == "__main__":
    unittest.main()
