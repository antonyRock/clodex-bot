"""Проверка golos_news без сети, Telegram и Claude: python3 bot/test_golos_news.py"""
import json, os, sys, tempfile, types, unittest
from datetime import date, timedelta
from unittest import mock

os.environ.setdefault("TG_TOKEN", "x")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.modules.setdefault("guard", types.ModuleType("guard"))
import golos_news as g  # noqa: E402


def item(**kw):
    return dict({"topic": "tts", "title": "Голос <X>", "text": "Описание & детали", "russian": "есть", "runs": "Mac, 400 МБ",
                 "license": "Apache 2.0", "verdict": "try", "why": "быстрый", "source": "HF",
                 "url": "https://huggingface.co/a/b"}, **kw)


class T(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        g.STATE = os.path.join(self.dir, "s.json")
        self.sent = []
        self.patches = [mock.patch.object(g, "send", lambda t, html_mode=True: self.sent.append(t) or {"ok": True}),
                        mock.patch.object(g, "link_ok", lambda u: True), mock.patch.object(sys, "argv", ["x"])]
        for p in self.patches:
            p.start()
        self.addCleanup(mock.patch.stopall)

    def day(self, weekday, answer):
        class D(date):
            @classmethod
            def today(cls):
                t = date(2026, 12, 21) + timedelta(days=weekday)
                return cls(t.year, t.month, t.day)
        ask = mock.Mock(side_effect=answer) if isinstance(answer, Exception) else mock.Mock(return_value=answer)
        with mock.patch.object(g, "date", D), mock.patch.object(g, "ask", ask), \
                mock.patch.object(g, "clean", lambda i, st, check=None: REAL_CLEAN(i, st, lambda u: True)):
            return g.main()

    def test_nothing_is_silent(self):
        self.assertEqual(self.day(0, []), 0)
        self.assertEqual(self.sent, [])

    def test_find_is_sent_once(self):
        self.day(0, [item()])
        self.day(1, [item(url="https://huggingface.co/a/b/")])
        self.assertEqual(len(self.sent), 1)
        self.assertIn("Голос &lt;X&gt;", self.sent[0])

    def test_sunday_summary(self):
        self.day(0, [item(verdict="wait", title="Ждём", url="https://a.ru/1")])
        self.day(6, [item(title="Берём")])
        self.assertEqual(len(self.sent), 2)
        self.assertIn("итог недели", self.sent[1])
        self.assertIn("Берём", self.sent[1])
        self.assertIn("Ждём", self.sent[1])

    def test_sunday_empty(self):
        self.day(6, [])
        self.assertIn("ничего стоящего", self.sent[0])

    def test_failure_reported_on_second_day(self):
        self.assertEqual(self.day(0, RuntimeError("нет сети")), 1)
        self.assertEqual(self.sent, [])
        self.day(1, RuntimeError("нет сети"))
        self.day(2, RuntimeError("нет сети"))
        self.assertEqual(len(self.sent), 1)
        self.day(3, [])
        self.assertEqual(json.load(open(g.STATE, encoding="utf-8"))["fails"], 0)

    def test_send_failure_keeps_item(self):
        with mock.patch.object(g, "send", mock.Mock(side_effect=OSError("telegram"))):
            with self.assertRaises(OSError):
                self.day(0, [item()])
        self.day(1, [item()])
        self.assertEqual(len(self.sent), 1)

    def test_bad_items_dropped(self):
        st = {"items": []}
        bad = [item(topic="x"), item(verdict="skip"), item(url="https://youtube.com/1"), "строка", {"title": "без ссылки"}]
        self.assertEqual(REAL_CLEAN(bad, st, lambda u: True), [])
        self.assertEqual(REAL_CLEAN([item()], st, lambda u: False), [])
        many = [item(url=f"https://a.ru/{i}", verdict="wait" if i < 3 else "try") for i in range(5)]
        got = REAL_CLEAN(many, st, lambda u: True)
        self.assertEqual([len(got), got[0]["verdict"]], [3, "try"])

    def test_broken_state_is_not_overwritten(self):
        open(g.STATE, "w").write("{битый")
        with self.assertRaises(ValueError):
            self.day(0, [item()])
        self.assertEqual(open(g.STATE).read(), "{битый")

    def test_limits(self):
        long = [item(title="я" * 60, text="я" * 220, why="я" * 110, url=f"https://a.ru/{i}") for i in range(3)]
        self.assertLess(len(g.render(long)), 4096)


REAL_CLEAN = g.clean
if __name__ == "__main__":
    unittest.main()
