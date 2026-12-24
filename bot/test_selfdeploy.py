"""Проверки выкладки кнопкой без Telegram и без сервера: python3 bot/test_selfdeploy.py
Git — во временных репозиториях: «GitHub» — пустой bare-репозиторий рядом."""
import os, subprocess, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import deferred
import selfdeploy as sd

tmp = tempfile.mkdtemp()
for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
             "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}.items():
    os.environ[k] = v
sd.FILE, sd.LOG, sd.RC, sd.DIFFS, sd.TREES, sd.OFFERS = (f"{tmp}/sd.json", f"{tmp}/sd.log", f"{tmp}/sd.rc", f"{tmp}/diffs",
                                                    f"{tmp}/runner", f"{tmp}/offers.json")
deferred.FILE = f"{tmp}/deferred.json"
ok = 0


def eq(got, want, what):
    global ok
    assert got == want, f"{what}: получили {got!r}, ждали {want!r}"
    ok += 1


def sh(*cmd, cwd=None):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    assert p.returncode == 0, (cmd, p.stderr)
    return p.stdout.strip()


def put(repo, path, text, msg="правка"):
    os.makedirs(os.path.dirname(os.path.join(repo, path)) or repo, exist_ok=True)
    open(os.path.join(repo, path), "w").write(text)
    sh("git", "add", path, cwd=repo)
    sh("git", "commit", "-q", "-m", msg, cwd=repo)
    return sh("git", "rev-parse", "HEAD", cwd=repo)


# --- защита: пути и слова в изменённых строках
D = lambda *lines: "diff --git a/bot/x.py b/bot/x.py\n--- a/bot/x.py\n+++ b/bot/x.py\n@@ -1,3 +1,3 @@\n" + "\n".join(lines)
eq(sd.guard(["bot/x.py", "night/y.py"], D(" a", "+b = 1", "-c = 2")), [], "обычная правка — можно")
eq(sd.guard(["bot/deferred.py"], ""), ["bot/deferred.py"], "механизм задач")
eq(sd.guard(["bot/selfdeploy.py", "deploy/render.py", "systemd/tg-bot.service", "auth/a.py", "nginx/brain.conf",
             "settings.example.json"], ""), ["bot/selfdeploy.py", "deploy/render.py", "auth/a.py"], "запрет — только механизм и вход")
eq(sd.check(["systemd/x", "nginx/b", "mac/mac_agent.py", "settings.example.json"], "")[1],
   ["Mac-помощник на Mac дома", "службы сервера", "доступ к сайту снаружи (nginx)", "файл настроек"], "расширение прав по путям")
eq(sd.check(["mac/mac_agent.py"], "diff --git a/mac/mac_agent.py b/mac/mac_agent.py\n@@ -1 +1 @@\n+               \"Bash(sw_vers*)\","),
   ([], ["Mac-помощник на Mac дома", "списки разрешённых команд и инструментов агентов"]), "С-305: команды Mac-помощника — можно, с ⚠️")
eq(sd.guard(["bot/bot.py"], D("+    if not private_owner(chat, uid):")), ["«private_owner» в изменённых строках"], "добавленная строка")
eq(sd.guard(["bot/bot.py"], D("-    if not private_owner(chat, uid):")), ["«private_owner» в изменённых строках"], "удалённая проверка")
eq(sd.guard(["bot/bot.py"], D("     if not private_owner(chat, uid):", "+x = 1")), [], "слово в неизменённой строке не в счёт")
eq(sd.guard(["bot/bot.py"], D('+ALLOWED.add(1)', '+cmd += ["--permission-mode", "bypassPermissions"]')),
   ["«ALLOWED» в изменённых строках", "«bypassPermissions» в изменённых строках"], "несколько слов")
eq(sd.check(["night/run.sh"], "diff --git a/night/run.sh b/night/run.sh\n@@ -1 +1 @@\n+claude --allowedTools Bash"),
   ([], ["списки разрешённых команд и инструментов агентов"]), "слова — в любом файле")
eq(sd.guard(["bot/x.py"], "diff --git a/bot/x.py b/bot/x.py\n--- a/DENY\n+++ b/DENY\n@@ -1 +1 @@\n+a"), [], "заголовки diff не в счёт")

# --- кнопки: разбор callback_data
S = "0123456789abcdef0123456789abcdef01234567"
eq(sd.parse(sd.data("go", "task/S-237", S)), ("go", "task/S-237", S), "туда и обратно")
eq(len(sd.data("diff", "task/S-99999", S).encode()) <= 64, True, "в лимите 64 байта")
eq(sd.parse(f"sd:go:S-237:{S[:12]}"), None, "короткий хэш не принимаем")
eq(sd.parse(f"sd:rm:S-237:{S}"), None, "неизвестное действие")
eq(sd.parse(f"sd:go:../main:{S}"), None, "чужая ветка")
eq(sd.parse(f"sd:go:S-237:{S}x"), None, "лишнее в конце")
eq(sd.parse(None), None, "пусто")
eq(sd.parse(sd.data("back", "", S)), ("back", "", S), "откат — без ветки")
eq(sd.parse(f"sd:back:S-1:{S}"), None, "у отката ветки нет")
eq(sd.task_id("task/S-305"), "С-305", "номер задачи кириллицей")
sd.shown(S, now=1000)
eq((sd.fresh(S, now=1000 + 29 * 60), sd.fresh(S, now=1000 + 31 * 60), sd.fresh("0" * 40, now=1000)), (True, False, False),
   "кнопки — 30 минут")
eq(deferred.branch("С-237"), "task/S-237", "ветка задачи — латиницей")

# --- временный «GitHub» и репозиторий сервера
origin, repo = f"{tmp}/origin.git", f"{tmp}/repo"
sh("git", "init", "-q", "--bare", "-b", "main", origin)
sh("git", "clone", "-q", origin, repo)
sh("git", "checkout", "-q", "-b", "main", cwd=repo)
put(repo, "bot/a.py", "A = 1\n")
put(repo, "bot/b.py", "B = 1\n")
sh("git", "push", "-q", "-u", "origin", "main", cwd=repo)


def task(name, files, base="main"):
    """Ветка задачи с коммитом — как после отложенной задачи. Возвращает хэш."""
    sh("git", "checkout", "-q", "-b", name, base, cwd=repo)
    sha = None
    for path, text in files.items():
        sha = put(repo, path, text)
    sh("git", "checkout", "-q", "main", cwd=repo)
    return sha


def origin_main():
    return sh("git", "rev-parse", "main", cwd=origin)


# коммит не изменился / изменился
s1 = task("task/S-1", {"bot/a.py": "A = 2\n"})
eq(sd.same("task/S-1", s1, repo), True, "ветка на показанном коммите")
eq(sd.same("task/S-9", s1, repo), False, "ветки нет")
eq(sd.same("task/S-1", "", repo), False, "пустой хэш")
sh("git", "checkout", "-q", "task/S-1", cwd=repo)
s1b = put(repo, "bot/a.py", "A = 3\n", "Бот отвечает быстрее\n\nЗачем: меньше ждать")
sh("git", "checkout", "-q", "main", cwd=repo)
eq(sd.same("task/S-1", s1, repo), False, "после показа появился коммит")
eq(sd.publish("task/S-1", s1, repo, server=False)[0], "", "старый хэш — не выкладываем")

# предложение после задачи
text, kb = sd.offer("С-1", repo)
eq(("bot/a.py" in text, s1b[:8] in text, "- правка\n- Бот отвечает быстрее\n  Зачем: меньше ждать" in text, "⚠️" in text),
   (True, True, True, False), "файлы, коммит и что меняется словами агента")
eq((kb["inline_keyboard"][0][0]["text"], sd.fresh(s1b)), ("✅ Применить", True), "кнопка и время показа")
eq(kb["inline_keyboard"][0][0]["callback_data"], f"sd:go:S-1:{s1b}", "кнопка «Применить» привязана к коммиту")
eq(sd.offer("С-404", repo), None, "ветки нет — предлагать нечего")
s2 = task("task/S-2", {"deploy/deploy.py": "x = 1\n"})
text, kb = sd.offer("С-2", repo)
eq((sd.WARN in text, [b["text"] for r in kb["inline_keyboard"] for b in r]), (True, ["🔍 Показать изменения", "❌ Отмена"]),
   "механизм выкладки — без кнопки «Применить»")
s2m = task("task/S-22", {"mac/mac_agent.py": "allowed = ['Bash(sw_vers*)']\n"})
text, kb = sd.offer("С-22", repo)
eq(("⚠️ Расширяет права: Mac-помощник на Mac дома" in text, kb["inline_keyboard"][0][0]["text"]), (True, "✅ Применить"),
   "расширение прав — с ⚠️, но кнопка есть")
eq(sd.publish("task/S-2", s2, repo, server=False)[1].startswith(sd.WARN), True, "и выложить в обход нельзя")
eq(origin_main() == sh("git", "rev-parse", "main", cwd=repo), True, "GitHub не тронут")

# показать изменения
t, path = sd.diff_view("task/S-1", s1b, repo)
eq(("+A = 3" in t, path), (True, None), "короткий diff — в сообщении")
s3 = task("task/S-3", {"bot/big.py": "x = 1\n" * 1000})
t, path = sd.diff_view("task/S-3", s3, repo)
eq((len(t) < 3500, os.path.exists(path or "")), (True, True), "длинный — обрезан и файлом")

# выложить: перемотка
new, err = sd.publish("task/S-1", s1b, repo, server=False)
eq((err, new, origin_main(), sh("git", "rev-parse", "main^2", cwd=origin)), ("", new, new, s1b), "всегда коммит слияния")
sh("git", "pull", "-q", "--ff-only", cwd=repo)   # как deploy.py
eq(sh("git", "worktree", "list", cwd=repo).count("\n"), 0, "временная рабочая копия убрана")

# выложить: main ушёл вперёд — слияние без конфликтов
s4 = task("task/S-4", {"bot/c.py": "C = 1\n"}, base="HEAD~1")
new, err = sd.publish("task/S-4", s4, repo, server=False)
eq((err, sh("git", "rev-parse", "main^2", cwd=origin)), ("", s4), "коммит слияния")
sh("git", "pull", "-q", "--ff-only", cwd=repo)

# конфликт, падающая проверка, не компилируется — ничего не выкладываем
before = origin_main()
s5 = task("task/S-5", {"bot/a.py": "A = 5\n"}, base="HEAD~2")
eq(sd.publish("task/S-5", s5, repo, server=False)[1].startswith("ветка не сливается"), True, "конфликт")
s6 = task("task/S-6", {"bot/test_x.py": "raise SystemExit('сломано')\n"})
eq(sd.publish("task/S-6", s6, repo, server=False)[1].startswith("не прошла проверка bot/test_x.py"), True, "тест упал")
s7 = task("task/S-7", {"bot/d.py": "def (\n"})
eq(sd.publish("task/S-7", s7, repo, server=False)[1].startswith("не компилируется bot/d.py"), True, "синтаксис")
eq(origin_main(), before, "после ошибок GitHub не тронут")
open(f"{repo}/bot/a.py", "a").write("# правка на сервере\n")
eq(sd.publish("task/S-4", s4, repo, server=False)[1], "в репозитории на сервере есть незакоммиченные правки", "грязная копия сервера")
sh("git", "checkout", "--", "bot/a.py", cwd=repo)

# отклонить
os.makedirs(sd.TREES, exist_ok=True)
sh("git", "worktree", "add", "-q", sd.tree_of("task/S-6"), "task/S-6", cwd=repo)
eq(sd.reject("task/S-6", S, repo).startswith("В ветке появились"), True, "чужой хэш — не удаляем")
eq(sd.reject("task/S-6", s6, repo).startswith("❌"), True, "отклонил")
eq((sd.head("task/S-6", repo), os.path.isdir(sd.tree_of("task/S-6"))), ("", False), "ветка и рабочая копия удалены")
eq(sd.reject("task/S-6", s6, repo).startswith("Этой ветки уже нет"), True, "второе нажатие")

# кнопка целиком: поток, запуск деплоя (заглушка) и итог после «перезапуска»
got = []
s8 = task("task/S-8", {"bot/e.py": "E = 1\n"})
deferred._running({"id": "С-9", "title": "другая"})
eq(sd.start("task/S-8", s8, {"chat": 1}, lambda *a: got.append(a), repo, server=False).startswith("Сейчас идёт"), True,
   "идёт отложенная задача — не перезапускаем бота")
deferred._running(None)


def fake_deploy():
    open(sd.LOG, "w").write("Изменится файлов: 1\nГотово: abc. tg-bot — active.\n")
    open(sd.RC, "w").write("0\n")
    return ""


eq(sd.start("task/S-8", s8, {"chat": 1}, lambda *a: got.append(a), repo, server=False, run=fake_deploy).startswith("⏳"), True, "запуск")
for _ in range(100):
    if len(got) >= 2:
        break
    time.sleep(0.1)
eq([g[2] for g in got], [False, True], "сначала «запустил деплой», потом итог")
eq((got[1][1].startswith("✅ Выложено. Готово: abc. tg-bot — active."), "↩️ Откатить" in got[1][1], os.path.exists(sd.FILE),
    sd.head("task/S-8", repo)), (True, True, False, ""), "итог, запись выкладки убрана, ветка удалена")
m8 = origin_main()
eq(got[1][3]["inline_keyboard"][0][0]["callback_data"], f"sd:back:{m8}", "под итогом — «Откатить» к коммиту слияния")
sh("git", "pull", "-q", "--ff-only", cwd=repo)

# откатить: revert коммита слияния, деплой, итог без новой кнопки
eq(sd.revert(s1b, repo, server=False)[1], "это не выкладка кнопкой — откатывать так не буду", "обычный коммит не откатываем")
got.clear()
eq(sd.start("", m8, {"chat": 1}, lambda *a: got.append(a), repo, server=False, run=fake_deploy, back=True).startswith("⏳"), True, "откат")
for _ in range(100):
    if len(got) >= 2:
        break
    time.sleep(0.1)
sh("git", "pull", "-q", "--ff-only", cwd=repo)
eq((os.path.exists(f"{repo}/bot/e.py"), got[1][1].startswith("↩️ Откатил"), got[1][3], sd.head("task/S-8", repo)),
   (False, True, None, ""), "файл выкладки убран, итог отката без кнопки")
eq(sd.revert(m8, repo, server=False)[1], "эту выкладку уже откатили", "второй откат")
eq(sd.start("task/S-8", s8, {"chat": 1}, lambda *a: got.append(a), repo, server=False).startswith("Ветка изменилась"), True, "повторное нажатие")
eq(sd.result(2, "СТОП: эти файлы правили на сервере\n /x")[1], False, "деплой упал")

# после перезапуска бота итог пришлёт новый процесс
sd._save({"chat": 1, "sha": S})
open(sd.RC, "w").write("1\n")
open(sd.LOG, "w").write("ошибка\n")
got.clear()
sd.watch(lambda *a: got.append(a), wait=1)
eq((got[0][0]["chat"], got[0][2], "код 1" in got[0][1]), (1, False, True), "resume → итог с ошибкой")
print(f"ok: {ok}")
