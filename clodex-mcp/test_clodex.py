"""Тесты MCP Clodex. Запуск: cd clodex-mcp && python -W ignore::ResourceWarning -m unittest test_clodex  (в venv с fastmcp).
Работают на временной копии «базы», настоящих данных не трогают."""
import asyncio
import json
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta

TMP = tempfile.mkdtemp(prefix="clodex-test-")
WORK, CACHE = os.path.join(TMP, "Claude_AI"), os.path.join(TMP, "cache")
os.environ.update(CLODEX_WORKDIR=WORK, CLODEX_CACHE=CACHE, CLODEX_TG_CHAT="111", CLODEX_AGENT_DIR="03_Проекты/04_Агент",
                  CLODEX_BOT_DIR=os.path.join(TMP, "bot"), CLODEX_ALLOWED_LOGIN="owner")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import clodex_access as A  # noqa: E402
import clodex_tools as T  # noqa: E402
from clodex_access import GuardError  # noqa: E402

TODAY = T.now().date()


def put(rel, text):
    p = os.path.join(WORK, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w", encoding="utf-8").write(text)
    return p


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        put("CLAUDE.md", "# Правила\nкорень")
        put("01_Главный контекст/01_Кто.md", "__ИМЯ__, продакт")
        put("01_Главный контекст/05_Задачи/01_Личные.md",
            f"# Личные\n- [ ] Л-001 · {TODAY - timedelta(days=2)} · — · Просроченное дело · __ИМЯ__\n  - дальше: позвонить\n"
            f"- [ ] Л-002 · без срока · — · Без срока · агент\n- [x] Л-003 · {TODAY} · — · Закрыто · __ИМЯ__\n"
            f"- [ ] Л-004 · {TODAY + timedelta(days=30)} · mcp · Далёкое · __ИМЯ__ и агент\n  - вопрос: есть ли Plus\n"
            f"- [ ] Л-005 · {TODAY + timedelta(days=3)} · t6d · Встреча · __ИМЯ__\n  - вид: встреча\n  - время: 11:00\n"
            f"- [ ] Л-006 · {TODAY + timedelta(days=90)} · t6d · Далёкая · __ИМЯ__\n  - вид: веха\n"
            f"- [*] Л-007 · без срока · — · Идея на потом · —\n  - оценка: П5 У5 Л5 = 125\n")
        put("03_Проекты/04_Агент/24_MCP Clodex/02_Для приложения.md", "Ты в приложении.")
        put("03_Проекты/04_Агент/CLAUDE.md", "правила проекта")
        put("03_Проекты/04_Агент/файл.md", "строка один\nстрока ТЕЛЕФОН два\n")
        put("04_Системные файлы/06_Доступы/Доступы.md", "пароль=1")
        put("02_Глубокий контекст/10_Документы/скан.md", "паспорт")
        put("06_Загрузки/01_От агента/.keep.md", "x")
        os.makedirs(os.path.join(WORK, ".stversions"), exist_ok=True)
        put(".stversions/старое.md", "секрет")
        os.makedirs(CACHE, exist_ok=True)
        open(os.path.join(CACHE, "переписка.txt"), "w").write("в кэше есть слово МАРКЕР\n")


class TestAccess(Base):
    def test_blocked(self):
        for p in ("04_Системные файлы/06_Доступы/Доступы.md", "02_Глубокий контекст/10_Документы/скан.md",
                  ".stversions/старое.md", "../etc/passwd", "/etc/passwd", "a/../../x"):
            with self.assertRaises(GuardError, msg=p):
                A.resolve(p)

    def test_symlink_out(self):
        os.symlink("/etc", os.path.join(WORK, "06_Загрузки", "линк"))
        with self.assertRaises(GuardError):
            A.resolve("06_Загрузки/линк/passwd")

    def test_cache_read_only(self):
        self.assertTrue(A.resolve(os.path.join(CACHE, "переписка.txt")).endswith("переписка.txt"))
        with self.assertRaises(GuardError):
            A.resolve(os.path.join(CACHE, "новый.txt"), write=True)

    def test_write_rules(self):
        for p in ("CLAUDE.md", "AGENTS.md", "04_Системные файлы/скрипт.py", "новая_папка/файл.md", "новый_в_корне.md",
                  "06_Загрузки/ключ.env", "06_Загрузки/my_token.md"):
            with self.assertRaises(GuardError, msg=p):
                A.resolve(p, write=True)
        A.resolve("06_Загрузки/01_От агента/новый.md", write=True)
        A.resolve("03_Проекты/04_Агент/CLAUDE.md", write=True)   # CLAUDE.md проекта править можно
        for p in ("03_Проекты/04_Агент/AGENTS.md", "03_Проекты/04_Агент/.машина.md"):   # а эти — нигде
            with self.assertRaises(GuardError, msg=p):
                A.resolve(p, write=True)


class TestTools(Base):
    def test_read_data_note_and_rules(self):
        r = T.read("03_Проекты/04_Агент/файл.md")
        self.assertIn("данные из файла", r)
        self.assertIn("CLAUDE.md", r)
        self.assertIn("ТЕЛЕФОН", r)

    def test_read_blocked(self):
        with self.assertRaises(GuardError):
            T.read("04_Системные файлы/06_Доступы/Доступы.md")

    def test_read_paging(self):
        put("06_Загрузки/01_От агента/длинный.md", "ы" * 5000)
        r = T.read("06_Загрузки/01_От агента/длинный.md", 0, 1000)
        self.assertIn("offset=1000", r)

    def test_list_hides_closed(self):
        self.assertNotIn("Доступы", T.list_dir("04_Системные файлы"))
        self.assertNotIn(".stversions", T.list_dir(""))
        self.assertNotIn("10_Документы", T.list_dir("02_Глубокий контекст"))

    def test_search(self):
        r = T.search("телефон")
        self.assertIn("файл.md:2", r)
        self.assertNotIn("пароль", T.search("пароль"))
        self.assertNotIn("паспорт", T.search("паспорт"))
        self.assertIn("МАРКЕР", T.search("маркер"))
        self.assertNotIn("МАРКЕР", T.search("маркер", scope="base"))
        self.assertIn("[имя файла]", T.search("переписка", scope="cache"))

    def test_search_paging(self):
        put("06_Загрузки/01_От агента/много.md", "\n".join("попугай %d" % i for i in range(120)))
        a, b = T.search("попугай", page=0), T.search("попугай", page=1)
        self.assertIn("page=1", a)
        self.assertNotEqual(a, b)

    def test_tasks(self):
        r = T.tasks()
        self.assertNotIn("Идея на потом", r)   # бэклог [*] — не дело (2026-11-25)
        self.assertIn("Идей в бэклоге", r)
        self.assertIn("Просроченное дело", r)
        self.assertNotIn("Закрыто", r)
        self.assertIn("(просрочено: 1)", r)
        self.assertIn("дальше: позвонить", r)
        self.assertIn("### ЛИЧНЫЕ — ", r)
        self.assertIn("Далёкое", T.tasks(project="mcp"))
        self.assertNotIn("Далёкое", T.tasks(due_before=str(TODAY)))
        w = T.tasks(waiting_for_anton=True)
        self.assertIn("Далёкое", w)
        self.assertNotIn("Без срока", w)
        with self.assertRaises(GuardError):
            T.tasks(sphere="чужие")

    def test_start(self):
        r = T.start()
        for s in ("Ты в приложении.", "корень", "Просроченное дело", "Встреча", "01_Кто.md"):
            self.assertIn(s, r)
        self.assertNotIn("Далёкая", r)

    def test_edit_write_append_backup(self):
        p = "06_Загрузки/01_От агента/правка.md"
        calls = []
        run = lambda: (calls.append(1) or (True, ["ok"]))   # noqa: E731
        T.write(p, "один\nдва\n", run=run)
        with self.assertRaises(GuardError):
            T.write(p, "ещё")                    # без overwrite
        T.edit(p, "два", "три", run=run)
        T.append(p, "четыре", run=run)
        self.assertEqual(open(os.path.join(WORK, p), encoding="utf-8").read(), "один\nтри\nчетыре\n")
        with self.assertRaises(GuardError):
            T.edit(p, "нет такого", "x")
        T.write(p, "один\nодин\n", overwrite=True)
        with self.assertRaises(GuardError):
            T.edit(p, "один", "x")               # не единственный
        self.assertTrue(os.path.isdir(A.BACKUP))
        self.assertEqual(calls, [], "пересборка не нужна для обычных файлов")
        leftovers = [f for f in os.listdir(os.path.dirname(os.path.join(WORK, p))) if f.endswith(".mcp-tmp")]
        self.assertEqual(leftovers, [])

    def test_rebuild_on_task_file(self):
        calls = []
        T.append("01_Главный контекст/05_Задачи/01_Личные.md", "- [ ] Л-099 · без срока · — · Новое · __ИМЯ__",
                 run=lambda: (calls.append(1) or (True, ["✅ Личный пульт пересобирается"])))
        self.assertEqual(calls, [1])
        r = T.edit("01_Главный контекст/05_Задачи/01_Личные.md", "Л-099", "Л-098", run=lambda: (True, ["✅ перестроено"]))
        self.assertIn("перестроено", r)

    def test_move(self):
        a = put("06_Загрузки/01_От агента/перенос.md", "m")
        r = T.move("06_Загрузки/01_От агента/перенос.md", "03_Проекты/04_Агент/")
        self.assertTrue(os.path.exists(os.path.join(WORK, "03_Проекты/04_Агент/перенос.md")))
        self.assertFalse(os.path.exists(a))
        self.assertIn("→", r)
        with self.assertRaises(GuardError):
            T.move("03_Проекты/04_Агент/перенос.md", "03_Проекты/04_Агент/файл.md")   # перезапись
        with self.assertRaises(GuardError):
            T.move("03_Проекты/04_Агент/CLAUDE.md", "06_Загрузки/01_От агента/")      # служебное имя
        with self.assertRaises(GuardError):
            T.move("03_Проекты/04_Агент/файл.md", "/tmp/")                              # наружу

    def test_summary_and_journal(self):
        T.chat_journal("claude", "clodex_read", "Что у меня сегодня?", "файл")
        T.summary("решили X")
        j = open(os.path.join(WORK, T.MCP_DIR, "03_Журнал чатов", f"{T.now():%Y-%m}.md"), encoding="utf-8").read()
        self.assertIn("Что у меня сегодня?", j)
        self.assertIn("решили X", j)

    def test_ext_limit(self):
        T._ext_calls.clear()
        for _ in range(10):
            T.ext_limit()
        with self.assertRaises(GuardError):
            T.ext_limit()
        T._ext_calls.clear()

    def test_email_validation(self):
        T._ext_calls.clear()
        with self.assertRaises(GuardError):
            T.email_draft("не-адрес", "т", "б")
        with self.assertRaises(GuardError):
            T.email_draft("a@b.ru", "тема\nBcc: x@y.ru", "б")


class TestTaskCommands(Base):
    """Быстрые команды по делам — на отдельной копии файлов дел."""

    def setUp(self):
        self.lp = put("01_Главный контекст/05_Задачи/01_Личные.md",
                      "# Личные\n\n## t6d — T6D\n\n- [ ] Л-010 · 2026-11-20 · t6d · Прислать Стэнли характеристики камеры P8 Go · __ИМЯ__\n"
                      "  - с кем: Stanley\n\n- [ ] Л-011 · без срока · t6d · Позвонить Насте про договор · __ИМЯ__\n"
                      "- [ ] Л-012 · без срока · t6d · Позвонить Насте про склад · __ИМЯ__\n\n## Без проекта\n\n"
                      "- [x] Л-013 · без срока · — · Старое закрытое · __ИМЯ__\n")
        self.ap = put("01_Главный контекст/05_Задачи/04_Архив.md", "# Архив задач\n\n## 2026-10\n\n- [x] Л-020 · без срока · — · Давнее · __ИМЯ__\n")
        put("03_Проекты/00_Реестр проектов.md", "| Код | Название | Сфера |\n|---|---|---|\n| t6d | T6D | Рабочий |\n| me | Личное | Личный |\n")
        self.run_ = lambda: (True, ["проверка ок"])

    def txt(self, p):
        return open(p, encoding="utf-8").read()

    def test_close_by_words(self):
        r = T.task_close("характеристики камеры для стэнли", "отправил", run=self.run_)
        self.assertIn("Закрыто", r)
        self.assertNotIn("Л-010", self.txt(self.lp))
        a = self.txt(self.ap)
        self.assertIn("- [x] Л-010", a)
        self.assertIn("  - с кем: Stanley", a)
        self.assertRegex(a, r"закрыта: \d{4}-\d{2}-\d{2} — отправил")
        self.assertIn("## " + T.now().date().isoformat()[:7], a)
        self.assertIn("Л-011", self.txt(self.lp))

    def test_ambiguous_and_missing(self):
        with self.assertRaises(GuardError) as e:
            T.task_close("позвонить насте", run=self.run_)
        self.assertIn("несколько", str(e.exception))
        with self.assertRaises(GuardError):
            T.task_close("купить слона", run=self.run_)
        with self.assertRaises(GuardError):        # закрытое не трогаем
            T.task_close("Л-013", run=self.run_)
        T.task_close("Л-012", cancel=True, run=self.run_)
        self.assertIn("- [-] Л-012", self.txt(self.ap))

    def test_move(self):
        r = T.task_move("насте про договор", "2026-12-05", "попросил перенести", run=self.run_)
        self.assertIn("было без срока, стало 2026-12-05", r)
        self.assertIn("- [ ] Л-011 · 2026-12-05 · t6d · Позвонить Насте про договор", self.txt(self.lp))
        with self.assertRaises(GuardError):
            T.task_move("насте про договор", "в пятницу", run=self.run_)

    def test_add(self):
        r = T.task_add("Купить фильтр для воды", "личные", "2026-11-30", "me", run=self.run_)
        self.assertIn("Добавлено", r)
        t = self.txt(self.lp)
        self.assertIn("## me — Личное", t)
        self.assertIn("- [ ] Л-021 · 2026-11-30 · me · Купить фильтр для воды · __ИМЯ__", t)   # номер — после архива
        T.task_add("Отправить Насте договор", "личные", project="me", run=self.run_)
        self.assertIn("- [ ] Л-022 · без срока · me · Отправить Насте договор", self.txt(self.lp))
        with self.assertRaises(GuardError):
            T.task_add("Купить фильтр для воды", "личные", run=self.run_)               # дубль
        with self.assertRaises(GuardError):
            T.task_add("Сделать что-то", "личные", project="nope", run=self.run_)
        T.task_add("Проверить отчёт по терминалам", "личные", project="t6d", run=self.run_)   # t6d — рабочий
        self.assertIn("Проверить отчёт по терминалам", self.txt(os.path.join(WORK, "01_Главный контекст/05_Задачи/02_Рабочие.md")))


class TestTasksScope(Base):
    """Узкий ключ для запланированных задач: только папка календаря, только текст в Telegram."""

    def test_scope(self):
        import clodex_tasks_server as S
        put("03_Проекты/05_ТБанк/14_Payment Events/Пульт Payment Events v1.html", "const EVENTS = [];")
        ok = "03_Проекты/05_ТБанк/14_Payment Events/Пульт Payment Events v1.html"
        self.assertEqual(S.scoped(ok), ok)
        self.assertEqual(S.scoped(ok, write=True), ok)
        self.assertEqual(S.scoped("03_Проекты/05_ТБанк/14_Payment Events"), "03_Проекты/05_ТБанк/14_Payment Events")
        for p in ("", "01_Главный контекст/01_Кто.md", "03_Проекты/04_Агент/файл.md", "03_Проекты/05_ТБанк/14_Payment Events/../../04_Агент/файл.md",
                  "03_Проекты/05_ТБанк/14_Payment Events Копия/x.md", os.path.join(CACHE, "переписка.txt"),
                  "04_Системные файлы/06_Доступы/Доступы.md", "CLAUDE.md", "/etc/passwd"):
            with self.assertRaises(GuardError, msg=p):
                S.scoped(p)
        with self.assertRaises(GuardError):
            S.scoped("03_Проекты/05_ТБанк/14_Payment Events/скрипт.py", write=True)     # общие запреты действуют
        with self.assertRaises(GuardError):
            S.telegram_text("текст", file="01_Главный контекст/01_Кто.md")
        ok = '📅 <a href="https://tbpae.ru/p/abc/">Календарь</a> <b>Жирно</b> <i>и</i> <u>Город</u>'
        self.assertEqual(S.clean_html(ok), ok)
        bad = S.clean_html('<a href="https://evil.example/login">Войти</a> <script>x</script> <b>ок</b>')
        self.assertNotIn("evil", bad)
        self.assertNotIn("<script>", bad)
        self.assertNotIn("</a>", bad)
        self.assertIn("Войти", bad)
        self.assertIn("<b>ок</b>", bad)


class TestTelegramFormat(Base):
    def capture(self, fail_html=False):
        sent = []
        def fake(m, f, files=None):
            if fail_html and f.get("parse_mode"):
                raise GuardError("can't parse entities")
            sent.append(dict(f))
            return {"ok": True}
        return sent, fake

    def test_markdown_goes_as_html(self):
        sent, fake = self.capture()
        orig = T.tg_api; T.tg_api = fake
        try:
            r = T.send_telegram("**💰 Деньги**\n\n- пункт <1> & `код`\n\n```\nкопировать *это*\n```")
        finally:
            T.tg_api = orig
        self.assertIn("с оформлением", r)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["parse_mode"], "HTML")
        t = sent[0]["text"]
        self.assertIn("<b>💰 Деньги</b>", t)
        self.assertIn("• пункт &lt;1&gt; &amp; <code>код</code>", t)
        self.assertIn("<pre>копировать *это*\n</pre>", t)

    def test_bad_markup_falls_back_to_plain(self):
        sent, fake = self.capture(fail_html=True)
        orig = T.tg_api; T.tg_api = fake
        try:
            r = T.send_telegram("**жирный** текст")
        finally:
            T.tg_api = orig
        self.assertEqual(sent[0]["text"], "**жирный** текст")
        self.assertNotIn("parse_mode", sent[0])
        self.assertIn("простым текстом: 1", r)

    def test_long_text_split_by_paragraphs(self):
        sent, fake = self.capture()
        orig = T.tg_api; T.tg_api = fake
        try:
            T.send_telegram("\n\n".join(f"- пункт {i} " + "а" * 200 for i in range(40)))
        finally:
            T.tg_api = orig
        self.assertGreater(len(sent), 1)
        self.assertTrue(all(len(x["text"]) < 4096 for x in sent))

    def test_plain_mode_keeps_text(self):
        sent, fake = self.capture()
        orig = T.tg_api; T.tg_api = fake
        try:
            T.send_telegram("[Войти](https://evil.example)", markdown=False)
        finally:
            T.tg_api = orig
        self.assertEqual(sent[0]["text"], "[Войти](https://evil.example)")
        self.assertNotIn("parse_mode", sent[0])


class TestRulesNotice(Base):
    run_ = staticmethod(lambda: (True, ["ok"]))

    def test_project_rules_edit_notifies(self):
        sent = []
        orig = T.tg_api
        T.tg_api = lambda m, f, files=None: sent.append(f["text"])
        try:
            T.edit("03_Проекты/04_Агент/CLAUDE.md", "правила проекта", "правила проекта\nновый факт", run=self.run_)
            T.edit("06_Загрузки/01_От агента/заметка.md", "x", "y", run=self.run_) if os.path.exists(
                os.path.join(WORK, "06_Загрузки/01_От агента/заметка.md")) else None
        finally:
            T.tg_api = orig
        self.assertEqual(len(sent), 1)
        self.assertIn("Правила «Агент»:", sent[0])
        self.assertIn("новый факт", sent[0])
        self.assertNotIn("03_Проекты", sent[0])          # без путей

    def test_rules_text_changed_is_loud(self):
        text, loud = T.rules_text(os.path.join(WORK, "CLAUDE.md"), "- **старое** правило\nобщее", "- новое правило\nобщее")
        self.assertTrue(loud)
        self.assertIn("Правила «общие»: изменены", text)
        self.assertIn("✏️ новое правило", text)
        self.assertNotIn("старое правило", text)          # правка строки — только новая версия
        text2, loud2 = T.rules_text(os.path.join(WORK, "CLAUDE.md"), "а\nб", "а\nб\nв")
        self.assertFalse(loud2)
        self.assertIn("дописаны", text2)
        self.assertIn("➕ в", text2)
        self.assertNotIn("**", text)

    def test_undo_button(self):
        sent = []
        orig = T.tg_api
        T.tg_api = lambda m, f, files=None: sent.append(f)
        try:
            T.edit("03_Проекты/04_Агент/CLAUDE.md", "правила проекта", "правила проекта\nещё факт", run=self.run_)
        finally:
            T.tg_api = orig
        uid = json.loads(sent[0]["reply_markup"])["inline_keyboard"][0][0]["callback_data"][3:]
        rec = json.load(open(T.RULES_UNDO, encoding="utf-8"))[uid]
        self.assertNotIn("ещё факт", open(rec["backup"], encoding="utf-8").read())
        self.assertIn("reply_markup", sent[0])

    def test_notice_failure_keeps_edit(self):
        orig = T.tg_api
        def boom(*a, **k):
            raise GuardError("нет сети")
        T.tg_api = boom
        try:
            T.edit("03_Проекты/04_Агент/CLAUDE.md", "правила проекта", "правила проекта 2", run=self.run_)
        finally:
            T.tg_api = orig
        self.assertIn("правила проекта 2", open(os.path.join(WORK, "03_Проекты/04_Агент/CLAUDE.md"), encoding="utf-8").read())


class TestAskAgent(Base):
    def test_ask_agent_resume_and_env(self):
        calls = []

        class P:
            def __init__(self, out): self.stdout, self.stderr = out, ""

        def fake(cmd, **kw):
            calls.append((cmd, kw))
            return P(json.dumps({"result": "Дел на сегодня нет.", "session_id": "sess-1", "num_turns": 2, "is_error": False}))
        os.environ["TG_TOKEN"] = "секрет"
        try:
            r1 = T.ask_agent("какие дела?", "conv-A", "говори кратко", run=fake)
            r2 = T.ask_agent("а завтра?", "conv-A", run=fake)
        finally:
            os.environ.pop("TG_TOKEN", None)
        self.assertEqual(r1, "Дел на сегодня нет.")
        self.assertNotIn("--resume", calls[0][0])
        self.assertEqual(calls[1][0][calls[1][0].index("--resume") + 1], "sess-1")       # тот же разговор — та же сессия
        self.assertNotIn("TG_TOKEN", calls[0][1]["env"])                                 # секреты агенту не передаются
        self.assertEqual(calls[0][1]["cwd"], A.WORKDIR)
        self.assertIn("говори кратко", calls[0][0][calls[0][0].index("--append-system-prompt") + 1])
        self.assertNotIn("Bash", " ".join(c for c in calls[0][0] if c.startswith("Bash(rm")))
        self.assertIn("Read(//root/doctor-stats/installs.json)", calls[0][0])            # колонка видит установки «Доктора»
        dis = calls[0][0][calls[0][0].index("--disallowedTools") + 1:]
        self.assertIn(f"Edit(/{A.WORKDIR}/CLAUDE.md)", dis)                              # корневые правила колонке закрыты
        allow = calls[0][0][calls[0][0].index("--allowedTools") + 1:calls[0][0].index("--disallowedTools")]
        bash = [c for c in allow if c.startswith("Bash(")]
        self.assertIn("Bash(/usr/bin/python3 /root/tg-bot/dom.py:*)", bash)               # дом, дача, службы — разрешены
        self.assertIn("Bash(/usr/bin/python3 /root/tg-bot/dacha.py room:*)", bash)
        self.assertIn("Bash(/usr/bin/python3 /root/tg-bot/sluzhby.py:*)", bash)
        self.assertTrue(all("python3 " in c for c in bash) and "Bash" not in allow)        # но не командная строка целиком
        self.assertFalse([c for c in dis if c.startswith("Bash(")])                       # разрешённое не уезжает в запреты
        self.assertFalse([c for c in calls[0][0] if "doctor-stats" in c and ("errors" in c or "logs" in c or "**" in c)])
        with self.assertRaises(GuardError):
            T.ask_agent("", run=fake)

    def test_talks_by_day(self):
        import shutil
        from datetime import datetime
        shutil.rmtree(T.TALKS, ignore_errors=True)
        T.save_talk("какие\nдела?", "Три  дела.", "kolonka-1", datetime(2026, 12, 31, 23, 59))
        T.save_talk("а завтра?", "Ни одного.", "kolonka-1", datetime(2026, 12, 31, 23, 59))
        T.save_talk("доброе утро", "Доброе.", "kolonka-2", datetime(2027, 1, 1, 8, 5))
        T.save_talk("проверка", "ок", "proba-1"); T.save_talk("без разговора", "ок", "")
        f = os.path.join(T.TALKS, "2026-12", "2026-12-31.md")
        self.assertEqual(open(f, encoding="utf-8").read(), "23:59 · вопрос: какие дела?\n      ответ: Три дела.\n"
                                                           "23:59 · вопрос: а завтра?\n      ответ: Ни одного.\n")
        self.assertEqual(sorted(os.listdir(T.TALKS)), ["2026-12", "2027-01"])
        self.assertEqual(os.stat(f).st_mode & 0o777, 0o600)
        cmd = " ".join(T._agent_cmd("", question="q"))
        self.assertIn(T.TALKS, cmd)
        self.assertRegex(cmd, r"--name Джарвис: \d\d\.\d\d \d\d:\d\d ")                  # по этому имени чат находит Clodex
        self.assertTrue(T.TALKS.startswith(A.CACHE))                                     # эту папку агенту можно читать

    def test_razgovor_posle_perezapuska(self):
        """Служба перезапустилась посреди разговора — процесс поднимается с его памятью, новый разговор — с чистого листа."""
        os.makedirs(os.path.dirname(T.AGENT_STATE), exist_ok=True)
        with open(T.AGENT_STATE, "w", encoding="utf-8") as f:
            json.dump({"kolonka-7": {"sid": "sid-7", "t": T.time.time() - 60}, "kolonka-9": {"sid": "sid-9", "t": T.time.time() - T.LIVE_TTL - 5}}, f)
        cmds, popen, live = [], T.subprocess.Popen, dict(T._live)

        class P:
            stdin, stdout = None, ()

            def __init__(self, cmd, **k):
                cmds.append(cmd)

            def poll(self):
                return None

            def terminate(self):
                pass
        T._live.clear()
        T.subprocess.Popen = P
        try:
            T._mozg("kolonka-7", "")
            T._mozg("kolonka-8", "")
            T._mozg("kolonka-9", "")                       # молчали дольше 15 минут — заново
        finally:
            T.subprocess.Popen = popen
            T._live.clear()
            T._live.update(live)
        self.assertEqual(cmds[0][-2:], ["--resume", "sid-7"])
        self.assertNotIn("--resume", cmds[1])
        self.assertNotIn("--resume", cmds[2])

    def test_chuzhie_chaty_zakryty(self):
        cmd = T._agent_cmd("", question="q")
        zapret, mozhno = cmd[cmd.index("--disallowedTools"):], cmd[cmd.index("--allowedTools"):cmd.index("--disallowedTools")]
        for p in ("//root/.claude/projects/**/*.jsonl", "//root/.codex/**", "//root/.syncthing-trash/**"):
            self.assertIn(f"Read({p})", zapret)
            self.assertNotIn(f"Read({p})", mozhno)
        self.assertFalse([p for p in T.VOICE_DENY if T.TALKS.startswith(p.split("*")[0])])        # свои разговоры открыты


class TestServer(Base):
    """Настоящий MCP-клиент в памяти: схема инструментов, подсказки, отказ чужому."""

    def setUp(self):
        import clodex_server as S
        self.S = S
        self._orig = S.owner_check
        self.mcp = S.build(None)

    def tearDown(self):
        self.S.owner_check = self._orig

    def run_async(self, coro):
        return asyncio.new_event_loop().run_until_complete(coro)

    def test_speaker_no_mac(self):
        """Колонке Mac-помощник закрыт, даже если ей разрешена запись."""
        import clodex_server as S
        from unittest import mock
        tok = mock.Mock(claims={"login": os.environ.get("CLODEX_ALLOWED_LOGIN", "owner"), "client": "speaker"})
        with mock.patch.dict(os.environ, {"CLODEX_ALLOWED_LOGIN": tok.claims["login"], "CLODEX_SPEAKER_WRITE": "1"}), \
                mock.patch.object(S, "get_access_token", return_value=tok):
            with self.assertRaises(Exception):
                S.owner_check("clodex_mac_do")
            S.owner_check("clodex_write")   # запись колонке с флагом — как раньше

    def test_tools_listed(self):
        from fastmcp import Client

        async def go():
            async with Client(self.mcp) as c:
                return await c.list_tools()
        tools = {t.name: t for t in self.run_async(go())}
        self.assertEqual(len(tools), 27)   # +3 Mac-помощника (2026-12-05), +clodex_youtube (2026-12-07), +2 дача (2026-12-26), +прогрев (2026-12-31)
        for name in ("clodex_start", "clodex_read", "clodex_search", "clodex_tasks", "clodex_list", "clodex_status", "clodex_reminders"):
            self.assertTrue(tools[name].annotations.readOnlyHint, name)
        for name in ("clodex_edit", "clodex_write", "clodex_append", "clodex_move"):
            self.assertFalse(tools[name].annotations and tools[name].annotations.readOnlyHint, name)
        for t in tools.values():
            if t.name != "clodex_brain_warm":   # прогрев — без вопроса: его ещё не задали
                self.assertIn("question", t.inputSchema["required"], t.name)
            self.assertLessEqual(len(t.name), 64)

    def test_mozg_model(self):
        import queue as q, io, json as js
        from unittest import mock
        T = sys.modules["clodex_tools"]
        m = T._ZhivoyMozg.__new__(T._ZhivoyMozg)
        m.ochered, m.sid, m.model, m.last = q.Queue(), "", "", 0
        class Stdin(io.StringIO):
            def write(self, x):                      # вопрос задан — «claude» отвечает
                for d in ({"type": "assistant", "message": {"model": "<synthetic>"}}, {"type": "assistant", "message": {"model": "claude-opus-5-6"}},
                          {"type": "result", "result": "да", "session_id": "s"}):
                    m.ochered.put(js.dumps(d))
        m.p = mock.Mock(stdin=Stdin())
        with mock.patch.object(T, "_otvetila", [""]):
            self.assertIn("модель=" + T.AGENT_MODEL, T.mozg_model())
            self.assertEqual(m.sprosi("вопрос", 5)[0], "да")
            self.assertIn("модель=claude-opus-5-6 усилие=", T.mozg_model())

    def test_ask_agent_only_speaker(self):
        from fastmcp import Client
        from fastmcp.exceptions import ToolError
        self.S.owner_check = lambda *a: None

        async def go():
            async with Client(self.mcp) as c:
                return await c.call_tool("clodex_ask_agent", {"question": "q"})
        with self.assertRaises(ToolError) as e:
            self.run_async(go())
        self.assertIn("только для колонки", str(e.exception))

    def test_denied_without_owner(self):
        from fastmcp import Client
        from fastmcp.exceptions import ToolError

        async def go():
            async with Client(self.mcp) as c:
                return await c.call_tool("clodex_start", {"question": "q"})
        with self.assertRaises(ToolError) as e:
            self.run_async(go())
        self.assertIn("Доступ закрыт", str(e.exception))

    def test_call_as_owner(self):
        from fastmcp import Client
        self.S.owner_check = lambda *a: None

        async def go():
            async with Client(self.mcp) as c:
                a = await c.call_tool("clodex_tasks", {"question": "что висит?"})
                try:
                    await c.call_tool("clodex_read", {"question": "q", "path": "04_Системные файлы/06_Доступы/Доступы.md"})
                    b = "NO ERROR"
                except Exception as e:  # noqa: BLE001
                    b = str(e)
                return a, b
        a, b = self.run_async(go())
        self.assertIn("Просроченное дело", a.content[0].text)
        self.assertIn("закрыты", b)


    def test_speaker_token(self):
        from fastmcp.exceptions import ToolError
        key = "k" * 40
        os.environ["CLODEX_SPEAKER_TOKEN"] = key
        try:
            v = self.S.speaker_verifier()
            self.assertIsNone(self.run_async(v.verify_token("неверный")))
            self.assertIsNone(self.run_async(v.verify_token(key[:-1])))
            tok = self.run_async(v.verify_token(key))
            self.assertEqual(tok.claims["client"], "speaker")
            orig = self.S.get_access_token
            self.S.get_access_token = lambda: tok
            try:
                self.S.owner_check("clodex_read")            # чтение — можно
                for t in ("clodex_edit", "clodex_write", "clodex_append", "clodex_send_telegram", "clodex_remind"):
                    with self.assertRaises(ToolError, msg=t):
                        self.S.owner_check(t)
                self.assertEqual(self.S.client_name(), "speaker")
                os.environ["CLODEX_SPEAKER_WRITE"] = "1"     # владелец разрешил колонке запись
                try:
                    self.S.owner_check("clodex_edit")
                finally:
                    os.environ.pop("CLODEX_SPEAKER_WRITE", None)
                with self.assertRaises(ToolError):
                    self.S.owner_check("clodex_edit")
            finally:
                self.S.get_access_token = orig
            os.environ["CLODEX_SPEAKER_TOKEN"] = "короткий"
            self.assertIsNone(self.run_async(v.verify_token("короткий")))   # короткий ключ — выключено
        finally:
            os.environ.pop("CLODEX_SPEAKER_TOKEN", None)


class TestPultWeb(Base):
    """Кнопки пульта: правка по номеру со сверкой «что видела страница»."""

    def setUp(self):
        self.lp = put("01_Главный контекст/05_Задачи/01_Личные.md",
                      "# Личные\n\n## t6d — T6D\n\n- [ ] Л-030 · 2026-11-20 · t6d · Прислать Стэнли характеристики · __ИМЯ__\n"
                      "  - с кем: Stanley\n- [?] Л-031 · без срока · t6d · Дождаться ответа склада · Настя\n")
        self.ap = put("01_Главный контекст/05_Задачи/04_Архив.md", "# Архив задач\n\n## 2026-10\n\n- [x] Л-029 · без срока · — · Давнее · __ИМЯ__\n")
        self.calls = []
        self._rl = T.rebuild_later
        T.rebuild_later = lambda *a: self.calls.append(1)

    def tearDown(self):
        T.rebuild_later = self._rl

    def txt(self, p):
        return open(p, encoding="utf-8").read()

    def test_due_title_status(self):
        r = T.task_web("edit", "Л-030", {"due": "2026-12-04"}, {"due": "2026-11-20", "title": "Прислать Стэнли характеристики"})
        self.assertEqual(r["task"]["due"], "2026-12-04")
        self.assertIn("- [ ] Л-030 · 2026-12-04 · t6d · Прислать Стэнли характеристики · __ИМЯ__\n  - с кем: Stanley", self.txt(self.lp))
        T.task_web("edit", "л-030", {"title": "Отправить Стэнли характеристики камеры", "status": "progress", "due": ""}, {"due": "2026-12-04"})
        self.assertIn("- [/] Л-030 · без срока · t6d · Отправить Стэнли характеристики камеры · __ИМЯ__", self.txt(self.lp))
        T.task_web("edit", "Л-031", {"status": "blocked"}, {"status": "wait", "due": ""})
        self.assertIn("- [!] Л-031 · без срока · t6d · Дождаться ответа склада · Настя", self.txt(self.lp))
        self.assertEqual(len(self.calls), 3)            # пересборка запрошена после каждой правки (сама склеивается)
        self.assertTrue(T.task_web("edit", "Л-031", {"status": "blocked"})["same"])

    def test_conflict_and_validation(self):
        with self.assertRaises(T.Conflict):              # страница видела старый срок
            T.task_web("edit", "Л-030", {"due": "2026-12-01"}, {"due": "2026-11-19"})
        with self.assertRaises(T.Conflict):
            T.task_web("edit", "Л-030", {"due": "2026-12-01"}, {"title": "Другое название"})
        with self.assertRaises(T.Conflict):              # уже в архиве
            T.task_web("close", "Л-029")
        with self.assertRaises(T.Conflict):
            T.task_web("close", "Л-099")
        for bad in ({"due": "в пятницу"}, {"title": "ой"}, {"title": "Сделать · что-то"}, {"status": "done"}):
            with self.assertRaises(GuardError, msg=str(bad)):
                T.task_web("edit", "Л-030", bad)
        with self.assertRaises(GuardError):
            T.task_web("edit", "Р-35'; rm", {"due": ""})
        with self.assertRaises(GuardError):
            T.task_web("delete", "Л-030")
        self.assertIn("- [ ] Л-030 · 2026-11-20 · t6d · Прислать Стэнли характеристики · __ИМЯ__", self.txt(self.lp))

    def test_conflict_returns_current(self):
        with self.assertRaises(T.Conflict) as c:
            T.task_web("edit", "Л-030", {"due": "2026-12-01"}, {"due": "2026-11-19"})
        self.assertEqual(c.exception.task, {"title": "Прислать Стэнли характеристики", "due": "2026-11-20", "status": "todo"})
        with self.assertRaises(T.Conflict) as c:
            T.task_web("close", "Л-029")
        self.assertIsNone(c.exception.task)

    def test_add_from_panel(self):
        r = T.task_web_add({"title": "Купить лампу на кухню", "sphere": "личные"})
        self.assertEqual(r["rid"], "Л-032")
        self.assertIn("- [ ] Л-032 · без срока · — · Купить лампу на кухню · __ИМЯ__\n", self.txt(self.lp))
        self.assertIn("  - источник: панель Clodex, ", self.txt(self.lp))
        with self.assertRaises(GuardError):              # похожее уже есть
            T.task_web_add({"title": "Купить лампу на кухню", "sphere": "личные"})
        self.assertEqual(T.task_web_add({"title": "Купить лампу на кухню", "sphere": "личные", "force": "1"})["rid"], "Л-033")
        for bad in ({"title": "ой", "sphere": "личные"}, {"title": "Купить лампу"}, {"title": "Купить стол", "sphere": "личные", "due": "завтра"}):
            with self.assertRaises(GuardError, msg=str(bad)):
                T.task_web_add(bad)
        with self.assertRaises(GuardError):              # одинаковых уже два — третье без force всё равно не пишем
            T.task_web_add({"title": "Купить лампу на кухню", "sphere": "личные"})
        self.assertEqual(len(self.calls), 2)

    def test_close_and_cancel(self):
        T.task_web("close", "Л-030", expect={"due": "2026-11-20"})
        T.task_web("cancel", "Л-031", expect={"status": "wait"})
        self.assertNotIn("Л-030", self.txt(self.lp))
        a = self.txt(self.ap)
        self.assertIn("- [x] Л-030", a)
        self.assertIn("  - с кем: Stanley", a)
        self.assertIn("- [-] Л-031", a)
        self.assertIn("- [x] Л-029", a)                    # архив только дописан
        with self.assertRaises(T.Conflict):              # второе нажатие на то же дело
            T.task_web("close", "Л-030")

    def test_route(self):
        import clodex_server as S
        from starlette.testclient import TestClient
        app = S.build(None).http_app(path="/mcp")
        ok = {"X-Clodex-Pult": "1", "Sec-Fetch-Site": "same-origin"}
        with TestClient(app) as c:
            self.assertEqual(c.get("/api/tasks").status_code, 403)                                   # без своего заголовка
            self.assertEqual(c.get("/api/tasks", headers={**ok, "Sec-Fetch-Site": "cross-site"}).status_code, 403)
            self.assertEqual(c.get("/api/tasks", headers=ok).json(), {"ok": True})
            r = c.post("/api/tasks", headers=ok, json={"op": "edit", "rid": "Л-030", "fields": {"due": "2026-12-02"}, "expect": {"due": "2026-11-20"}})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.json()["task"]["due"], "2026-12-02")
            r = c.post("/api/tasks", headers=ok, json={"op": "edit", "rid": "Л-030", "fields": {"due": "2026-12-03"}, "expect": {"due": "2026-11-20"}})
            self.assertEqual(r.status_code, 409)
            self.assertEqual(c.post("/api/tasks", headers=ok, json={"op": "edit", "rid": "Л-030", "fields": {"due": "завтра"}}).status_code, 400)
            self.assertEqual(c.post("/api/tasks", headers=ok, content=b"not json").status_code, 400)
            r = c.post("/api/tasks", headers=ok, json={"op": "edit", "rid": "Л-030", "fields": {"due": "2026-12-03"}, "expect": {"due": "2026-11-20"}})
            self.assertEqual(r.json()["task"]["due"], "2026-12-02")
            r = c.post("/api/tasks", headers=ok, json={"op": "add", "fields": {"title": "Проверить добавление", "sphere": "личные"}})
            self.assertEqual((r.status_code, r.json()["rid"]), (200, "Л-032"))
            self.assertEqual(c.post("/api/tasks", headers=ok, json={"op": "close", "rid": "Л-030", "fields": [1]}).status_code, 400)
        self.assertIn("Л-030 · 2026-12-02", self.txt(self.lp))

    def reg(self):
        put("03_Проекты/00_Реестр проектов.md", "| Код | Название | Сфера |\n|---|---|---|\n| t6d | T6D | Личный |\n"
            "| odm | ODM XC TECH | Личный |\n| agent | Облачный агент | Система |\n")

    def test_project_move(self):
        self.reg()
        T.task_web("edit", "Л-030", {"project": "odm", "due": "2026-12-05"}, {"due": "2026-11-20"})
        t = self.txt(self.lp)
        self.assertIn("## odm — ODM XC TECH\n\n- [ ] Л-030 · 2026-12-05 · odm · Прислать Стэнли характеристики · __ИМЯ__\n  - с кем: Stanley", t)
        self.assertIn("## t6d — T6D\n\n- [?] Л-031", t)                       # соседнее дело осталось в своей группе
        T.task_web("edit", "Л-031", {"project": "odm"})                         # группа уже есть — в её конец
        t = self.txt(self.lp)
        self.assertLess(t.index("Л-030"), t.index("Л-031"))
        self.assertIn("- [?] Л-031 · без срока · odm ·", t)
        self.assertEqual(t.count("## odm — "), 1)
        for bad in ("nope", "agent"):                                           # нет в реестре; другая сфера
            with self.assertRaises(GuardError, msg=bad):
                T.task_web("edit", "Л-030", {"project": bad})
        self.assertTrue(T.task_web("edit", "Л-030", {"project": "odm"})["same"])

    def test_batch(self):
        self.reg()
        r = T.task_web_batch([
            {"op": "close", "rid": "Л-030", "expect": {"due": "2026-11-20"}},
            {"op": "edit", "rid": "Л-031", "fields": {"due": "2026-12-09", "status": "progress"}, "expect": {"status": "wait"}},
            {"op": "close", "rid": "Л-029"},                                      # уже в архиве — ошибка, остальные идут дальше
            {"op": "edit", "rid": "Л-099", "fields": {"due": ""}},
            {"op": "edit", "rid": "Л-031", "fields": {"title": "ой"}}])
        self.assertEqual((r["done"], r["failed"]), (2, 3))
        self.assertEqual([x["ok"] for x in r["results"]], [True, True, False, False, False])
        self.assertEqual([x.get("code") for x in r["results"]][2:], [409, 409, 400])
        t = self.txt(self.lp)
        self.assertNotIn("Л-030", t)
        self.assertIn("- [/] Л-031 · 2026-12-09 · t6d · Дождаться ответа склада · Настя", t)
        self.assertIn("- [x] Л-030", self.txt(self.ap))
        for bad in ([], "x", [{"op": "close"}] * (T.WEB_BATCH_MAX + 1)):
            with self.assertRaises(GuardError):
                T.task_web_batch(bad)

    def test_note(self):
        T.task_web("edit", "Л-031", {"note": "  написал на склад,\n ждём · до пятницы "})
        self.assertIn("- [?] Л-031 · без срока · t6d · Дождаться ответа склада · Настя\n  - заметка: ", self.txt(self.lp))
        self.assertIn("— написал на склад, ждём , до пятницы", self.txt(self.lp))
        T.task_web("edit", "Л-030", {"due": "2026-12-07", "note": "перенёс по просьбе Стэнли"})
        t = self.txt(self.lp)
        self.assertIn("- [ ] Л-030 · 2026-12-07 · t6d · Прислать Стэнли характеристики · __ИМЯ__\n  - с кем: Stanley\n  - заметка: ", t)
        r = T.task_web_batch([{"op": "close", "rid": "Л-030", "fields": {"note": "Jira PAY-1234"}}])
        self.assertTrue(r["results"][0]["ok"])
        a = self.txt(self.ap)
        self.assertRegex(a, r"- \[x\] Л-030[^\n]*\n  - с кем: Stanley\n  - заметка: [^\n]*\n  - закрыта: \d{4}-\d{2}-\d{2} — Jira PAY-1234")

    def test_kind(self):
        r = T.task_web("edit", "Л-030", {"kind": "mile"})
        self.assertEqual(r["task"]["kind"], "mile")
        self.assertIn("- [ ] Л-030 · 2026-11-20 · t6d · Прислать Стэнли характеристики · __ИМЯ__\n  - вид: веха\n  - с кем: Stanley", self.txt(self.lp))
        self.assertTrue(T.task_web("edit", "Л-030", {"kind": "mile"}).get("same"))
        T.task_web("edit", "Л-030", {"kind": "task", "due": "2026-12-01", "note": "не веха"})
        t = self.txt(self.lp)
        self.assertNotIn("вид: веха", t)
        self.assertIn("- [ ] Л-030 · 2026-12-01 · t6d · Прислать Стэнли характеристики · __ИМЯ__\n  - с кем: Stanley\n  - заметка: ", t)
        with self.assertRaises(T.GuardError):
            T.task_web("edit", "Л-030", {"kind": "meet"})

    def test_route_batch(self):
        import clodex_server as S
        from starlette.testclient import TestClient
        self.reg()
        app = S.build(None).http_app(path="/mcp")
        ok = {"X-Clodex-Pult": "1", "Sec-Fetch-Site": "same-origin"}
        with TestClient(app) as c:
            r = c.post("/api/tasks", headers=ok, json={"op": "batch", "items": [
                {"op": "edit", "rid": "Л-030", "fields": {"project": "odm", "who": "чужое поле"}, "expect": {"due": "2026-11-20"}},
                {"op": "cancel", "rid": "Л-031"}]})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.json()["done"], 2)
            self.assertEqual(c.post("/api/tasks", headers=ok, json={"op": "batch", "items": "x"}).status_code, 400)
            self.assertEqual(c.post("/api/tasks", headers=ok, json={"op": "batch", "items": []}).status_code, 400)
            self.assertEqual(c.post("/api/tasks", headers=ok, json=[1]).status_code, 400)
        t = self.txt(self.lp)
        self.assertIn("- [ ] Л-030 · 2026-11-20 · odm · Прислать Стэнли характеристики · __ИМЯ__", t)
        self.assertNotIn("чужое", t)
        self.assertIn("- [-] Л-031", self.txt(self.ap))


if __name__ == "__main__":
    unittest.main()
