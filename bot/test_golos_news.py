"""Проверка golos_news без сети, Telegram и Claude: python3 bot/test_golos_news.py"""
import io, json, os, sys, tempfile, types, unittest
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
                        mock.patch.object(g, "link_ok", lambda u: True),
                        mock.patch.object(g, "get_json", self.net),
                        mock.patch.object(g.urllib.request, "urlopen", self.rss), mock.patch.object(sys, "argv", ["x"])]
        for p in self.patches:
            p.start()
        self.addCleanup(mock.patch.stopall)

        self.models = {"GigaAM-v4": {"model.safetensors": "1", "README.md": "1"}}
        self.commits = [("c1", "Fx: onnx")]
        self.down, self.tags, self.repos, self.posts = "", {}, [], []

    def rss(self, req, timeout=0):
        """Лента Хабра: self.posts — (номер, заголовок, метка, дата RSS)."""
        if self.down and self.down in req.full_url:
            raise OSError("нет сети")
        rows = "".join(f"<item><title>{t}</title><guid>https://habr.com/ru/a/{n}/</guid><pubDate>{d}</pubDate>"
                       f"<category>{c}</category></item>" for n, t, c, d in self.posts)
        return io.BytesIO(f"<rss><channel>{rows}</channel></rss>".encode())

    def net(self, url):
        """Вместо Hugging Face и GitHub: self.models — файлы моделей, self.commits — правки, новые первыми."""
        if self.down and self.down in url:
            raise OSError("нет сети")
        if "author=" in url:
            return [{"id": "ai-sage/" + n, "sha": json.dumps(f), "pipeline_tag": self.tags.get(n, "automatic-speech-recognition"),
                     "lastModified": "2026-12-25T00:00:00Z"} for n, f in self.models.items()]
        if "?blobs" in url:
            files = self.models[url.split("?")[0].split("/")[-1]]
            return {"siblings": [{"rfilename": n, "blobId": b} for n, b in files.items()]}
        if "/orgs/" in url:
            return self.repos
        if "/commits" in url:
            return [{"sha": s, "html_url": "https://github.com/x/commit/" + s, "commit": {"message": m}}
                    for s, m in self.commits]
        return []

    def day(self, weekday, answer):
        class D(date):
            @classmethod
            def today(cls):
                t = date(2026, 12, 21) + timedelta(days=weekday)
                return cls(t.year, t.month, t.day)
        ask = mock.Mock(side_effect=answer) if isinstance(answer, Exception) else mock.Mock(return_value=answer)
        with mock.patch.object(g, "date", D), mock.patch.object(g, "ask", ask), \
                mock.patch.object(g, "clean", lambda i, st, check=None, must=(): REAL_CLEAN(i, st, lambda u: True, must)):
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

    HF = "https://huggingface.co/ai-sage/"

    def test_gigaam_first_run_only_remembers(self):
        self.day(0, [])
        self.assertEqual(self.sent, [])
        self.assertIn("ai-sage/GigaAM-v4", json.load(open(g.STATE, encoding="utf-8"))["gigaam"]["models"])

    def test_gigaam_new_model_sent_without_claude(self):
        self.day(0, [])
        self.models["GigaAM-v5"] = {"model.safetensors": "1"}
        self.day(1, [])                                   # Claude промолчал
        self.assertIn("GigaAM-v5: новая модель", self.sent[0])
        self.day(2, [])
        self.assertEqual(len(self.sent), 1)               # второй раз не пишем
        self.models["GigaAM-v6"] = {"model.safetensors": "1"}
        self.day(3, RuntimeError("claude"))               # Claude упал
        self.assertIn("GigaAM-v6", self.sent[1])

    def test_gigaam_old_model_updated(self):
        self.day(0, [])
        self.models["GigaAM-v4"]["README.md"] = "2"       # поправили описание — не новость
        self.day(1, [])
        self.assertEqual(self.sent, [])
        for d, blob in ((2, "2"), (3, "3")):              # файлы обновились дважды, ссылка та же — оба раза пишем
            self.models["GigaAM-v4"]["model.safetensors"] = blob
            self.day(d, [item(topic="stt", title="Разбор Claude", url=self.HF + "GigaAM-v4")])
        self.assertEqual(len(self.sent), 2)
        self.assertIn("Разбор Claude", self.sent[1])
        self.assertNotIn("обновились файлы", self.sent[1])

    def test_gigaam_waits_for_weights(self):
        self.day(0, [])
        self.models["GigaAM-v5"] = {"README.md": "1"}
        self.day(1, [])
        self.assertEqual(self.sent, [])
        self.models["GigaAM-v5"]["model.safetensors"] = "1"
        self.day(2, [])
        self.assertIn("GigaAM-v5", self.sent[0])

    def test_gigaam_commits(self):
        self.day(0, [])
        self.commits.insert(0, ("c2", "Fine-tuning (#105)"))
        must, maybe, _, _ = g.gigaam(g.load_state(), "2026-12-20")
        self.assertEqual([len(must), sum("c2" in m for m in maybe)], [0, 1])
        self.commits.insert(0, ("c3", "Add GigaAM-v5 (ru-en)"))
        self.day(1, [])
        self.assertIn("commit/c3", self.sent[0])
        self.day(2, [])
        self.assertEqual(len(self.sent), 1)

    def test_gigaam_source_down(self):
        self.down = "huggingface.co/api/models?author"
        self.day(0, [])                                   # первая сверка сорвалась
        self.day(1, [])
        self.assertEqual(sum("второй день не проверить" in t for t in self.sent), 1)
        self.down = ""
        self.day(2, [])                                   # заработало — старые модели новыми не считаем
        self.assertEqual(len(self.sent), 1)

    def test_gigaam_first_and_full_on_sunday(self):
        self.day(5, [item(url=f"https://a.ru/{i}") for i in range(3)])
        self.models["GigaAM-v5"] = {"model.safetensors": "1"}
        self.day(6, [])
        self.assertIn("🟡 Ждать", self.sent[1])
        self.assertLess(self.sent[1].index("GigaAM-v5"), self.sent[1].index("Голос &lt;X&gt;"))

    def test_gigaam_four_at_once_none_lost(self):
        self.day(0, [])
        for i in range(5, 9):
            self.models[f"GigaAM-v{i}"] = {"model.safetensors": "1"}
        self.day(1, [])
        self.day(2, [])
        self.assertEqual([t.count("новая модель") for t in self.sent], [3, 1])

    def test_sber_other_speech_models(self):
        self.day(0, [])
        self.models["GigaEdge-Models"] = {"tts/decoder.onnx": "1"}
        self.models["GigaChat9"] = {"model.safetensors": "1"}
        self.tags = {"GigaEdge-Models": "text-to-speech", "GigaChat9": "text-generation"}
        self.day(1, [])
        self.assertEqual(len(self.sent), 1)
        self.assertIn("🗣 Голос · <b>GigaEdge-Models: новая модель", self.sent[0])
        self.assertNotIn("GigaChat9", self.sent[0])

    def test_sber_known_models_not_news_after_upgrade(self):
        self.models["GigaEdge-Models"] = {"tts/decoder.onnx": "1"}
        self.day(0, [])
        st = json.load(open(g.STATE, encoding="utf-8"))   # отметки прежней версии: только GigaAM
        del st["gigaam"]["speech"], st["gigaam"]["models"]["ai-sage/GigaEdge-Models"]
        json.dump(st, open(g.STATE, "w", encoding="utf-8"))
        self.day(1, [])
        self.assertEqual(self.sent, [])
        self.models["GigaEdge-Models"]["tts/decoder.onnx"] = "2"
        self.day(2, [])
        self.assertIn("GigaEdge-Models: обновились файлы", self.sent[0])

    def test_sber_new_project_goes_to_claude(self):
        self.repos = [{"created_at": "2026-12-22T00:00:00Z", "html_url": "https://github.com/salute-developers/new"},
                      {"created_at": "2026-01-01T00:00:00Z", "html_url": "https://github.com/salute-developers/old"}]
        _, maybe, _, _ = g.gigaam({}, "2026-12-20")
        self.assertEqual([("/new" in m, "/old" in m) for m in maybe], [(True, False)])

    DAY = "Mon, 21 Dec 2026 10:00:00 GMT"

    def test_habr_voice_articles_only_and_once(self):
        self.posts = [(1, "Как звучит GigaAM", "asr", self.DAY), (2, "PHP теперь в GigaIDE", "php", self.DAY),
                      (3, "Старое о речи", "tts", "Mon, 07 Dec 2026 10:00:00 GMT"), (4, "Наша колонка", "синтез голоса", self.DAY)]
        self.day(0, [])                                   # статья в двух блогах сразу — в списке один раз
        self.assertEqual([self.sent[0].count(f"/a/{n}/") for n in (1, 2, 3, 4)], [1, 0, 0, 1])
        self.day(1, [])
        self.assertEqual(len(self.sent), 1)
        self.day(6, [])
        self.assertIn("Как звучит GigaAM", self.sent[1])
        self.assertNotIn("ничего стоящего", self.sent[1])

    def test_habr_goes_even_if_claude_failed(self):
        self.posts = [(1, "Синтез речи", "ml", self.DAY)]
        self.day(0, RuntimeError("claude"))
        self.assertIn("/a/1/", self.sent[0])
        self.day(1, [])
        self.assertEqual(len(self.sent), 1)

    def test_habr_down_then_article_arrives(self):
        self.posts, self.down = [(1, "Синтез речи", "ml", self.DAY)], "habr.com"
        self.day(0, [])
        self.assertEqual(self.sent, [])
        self.day(1, [])
        self.assertIn("не отвечает Хабр", self.sent[0])
        self.down = ""
        self.day(2, [])
        self.assertIn("/a/1/", self.sent[1])

    def test_limits(self):
        long = [item(title="я" * 60, text="я" * 220, why="я" * 110, url=f"https://a.ru/{i}") for i in range(3)]
        self.assertLess(len(g.render(long, [{"u": "https://habr.com/" + "1" * 40, "t": "я" * 120}] * 5)), 4096)


REAL_CLEAN = g.clean
if __name__ == "__main__":
    unittest.main()
