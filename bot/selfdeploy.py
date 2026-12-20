"""Выкладка кода, который написала отложенная задача, — только кнопкой владельца в Telegram.

- Задача закончилась, в её ветке task/<id> есть коммиты → offer(): список файлов и git diff --stat относительно main
  (механически, не пересказ агента) и кнопки «🚀 Выложить» / «🔍 Показать изменения» / «✖️ Отклонить».
- Кнопка привязана к хэшу коммита (в callback_data): ветка ушла дальше после показа — выкладки не будет. Текст в чате не считается.
- «Выложить»: слить ветку с origin/main во временной рабочей копии (перемотка или слияние без конфликтов), проверки
  (компиляция всех .py, bot/test_*.py, deploy.py --check), git push origin main, затем deploy.py отдельной службой (systemd-run):
  деплой перезапускает бота, и запущенный из бота процесс погиб бы вместе с ним. Итог бот сообщает после старта — resume().
- Защита guard(): правки механизма кнопок, прав и выкладки так не выкладываются — только деплой владельца с Mac или сайта.
  Это защита от случайности, а не стена (как DENY в deferred.py): настоящая защита — нажатие после просмотра изменений.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

import deferred

REPO = deferred.REPO
TREES = deferred.TREES
BASE = "origin/main"
FILE = "/root/tg-bot/selfdeploy.json"    # идущая выкладка: кому и куда сообщить итог после перезапуска бота
LOG = "/root/tg-bot/selfdeploy.log"      # вывод deploy.py
RC = "/root/tg-bot/selfdeploy.rc"        # код выхода deploy.py — появляется, когда деплой закончился
DIFFS = "/root/Claude_кэш/selfdeploy"    # длинный diff — файлом
WAIT = 20 * 60
GUARD_PATHS = ("bot/deferred.py", "bot/selfdeploy.py", "deploy/", "systemd/", "auth/", "nginx/", "settings.example.json")
GUARD_WORDS = ("allowedTools", "disallowedTools", "permission-mode", "ALLOWED", "private_owner", "DENY", "TOOLS",
               "selfdeploy", "dangerously", "bypassPermissions")
WARN = "⚠️ Меняет права или механизм выкладки — выкладывать только с Mac или сайта (деплой вручную)."
DATA = re.compile(r"^sd:(go|diff|no):([LRST]-\d+):([0-9a-f]{40})$")
_busy = threading.Lock()


def git(*args, cwd=REPO, timeout=120):
    return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=timeout)


def data(act, branch, sha):
    """callback_data кнопки: действие, ветка без «task/», полный хэш. Лимит Telegram — 64 байта."""
    s = f"sd:{act}:{branch.split('/', 1)[-1]}:{sha}"
    if len(s.encode()) > 64 or not DATA.match(s):
        raise ValueError("callback_data: " + s)
    return s


def parse(s):
    """callback_data → (действие, ветка, хэш) или None."""
    m = DATA.match(s or "")
    return (m.group(1), "task/" + m.group(2), m.group(3)) if m else None


def guard(files, diff):
    """Почему кнопкой выкладывать нельзя: список причин, пусто — можно.
    files — изменённые пути, diff — текст git diff; слова ищутся в добавленных и удалённых строках любого файла."""
    why = [f for f in files if f.startswith(GUARD_PATHS)]
    found, hunk = set(), False
    for ln in diff.split("\n"):
        if ln.startswith("diff --git"):
            hunk = False
        elif ln.startswith("@@"):
            hunk = True
        elif hunk and ln[:1] in "+-" and ln:
            found.update(w for w in GUARD_WORDS if w in ln)
    return why + [f"«{w}» в изменённых строках" for w in GUARD_WORDS if w in found]


def head(branch, repo=REPO):
    """Хэш ветки или "" — ветки нет."""
    return git("rev-parse", "--verify", "-q", f"refs/heads/{branch}", cwd=repo).stdout.strip()


def same(branch, sha, repo=REPO):
    """Ветка всё ещё на том коммите, что показали владельцу."""
    return bool(sha) and head(branch, repo) == sha


def changes(sha, repo=REPO, base=BASE):
    """(файлы, diff --stat, diff) — что коммит добавляет к main от общего предка; чужие правки main не в счёт."""
    rng = f"{base}...{sha}"
    names = git("diff", "--name-only", "-z", "--no-renames", rng, cwd=repo)
    if names.returncode:
        raise RuntimeError("git diff: " + names.stderr.strip()[-300:])
    files = [f for f in names.stdout.split("\0") if f]
    stat = git("diff", "--stat=80", "--no-renames", rng, cwd=repo).stdout.rstrip()
    diff = git("diff", "--no-renames", rng, cwd=repo).stdout
    return files, stat, diff


def tree_of(branch):
    return os.path.join(TREES, branch.split("/", 1)[-1])


def offer(tid, repo=REPO):
    """Сообщение после задачи: (текст, кнопки) или None — в ветке нет изменений относительно main."""
    branch = deferred.branch(tid)
    sha = head(branch, repo)
    if not sha:
        return None
    git("fetch", "-q", "origin", cwd=repo)   # не вышло — сравним с тем main, что уже есть
    files, stat, diff = changes(sha, repo)
    if not files:
        return None
    why = guard(files, diff)
    if len(stat) > 2500:
        stat = stat[:2500] + "\n…"
    text = (f"🔧 Код задачи готов, но не выложен (коммит {sha[:8]}).\n\n"
            f"Что меняется относительно main — файлов: {len(files)}\n\n{stat}")
    row = [{"text": "🔍 Показать изменения", "callback_data": data("diff", branch, sha)},
           {"text": "✖️ Отклонить", "callback_data": data("no", branch, sha)}]
    if why:
        text += f"\n\n{WARN}\nПочему: " + "; ".join(why[:6])
        return text, {"inline_keyboard": [row]}
    text += "\n\n«Выложить» — слить в main, прогнать проверки, отправить на GitHub и выложить на сервер. Бот перезапустится."
    return text, {"inline_keyboard": [[{"text": "🚀 Выложить", "callback_data": data("go", branch, sha)}], row]}


def diff_view(branch, sha, repo=REPO):
    """(текст для чата, путь к файлу с полным diff или None)."""
    try:
        files, stat, diff = changes(sha, repo)
    except Exception:
        return "Этого коммита уже нет — ветку отклонили или выложили.", None
    if not diff.strip():
        return "Изменений относительно main нет.", None
    head_line = f"🔍 Изменения коммита {sha[:8]} относительно main\n\n"
    if len(diff) <= 3000:
        return head_line + "```\n" + diff.replace("```", "'''") + "\n```", None
    os.makedirs(DIFFS, exist_ok=True)
    path = os.path.join(DIFFS, f"{branch.split('/', 1)[-1]}-{sha[:8]}.diff")
    with open(path, "w", encoding="utf-8") as f:
        f.write(diff)
    return head_line + "```\n" + diff[:2500].replace("```", "'''") + "\n…\n```\n\nЦеликом — в файле ниже.", path


def busy_task(branch):
    """Идёт отложенная задача: перезапуск бота при выкладке её прервёт, а эту ветку она ещё меняет."""
    now = deferred.running()
    return now and (now.get("title") or "задача")


def drop(branch, repo=REPO):
    """Убрать рабочую копию и ветку задачи."""
    path = tree_of(branch)
    if os.path.isdir(path):
        git("worktree", "remove", "--force", path, cwd=repo)
    git("worktree", "prune", cwd=repo)
    r = git("branch", "-D", branch, cwd=repo)
    if r.returncode:
        raise RuntimeError(r.stderr.strip()[-300:])


def reject(branch, sha, repo=REPO):
    """«Отклонить»: удалить ветку и рабочую копию задачи. Возвращает строку владельцу."""
    if not head(branch, repo):
        return "Этой ветки уже нет — её выложили или отклонили раньше."
    if not same(branch, sha, repo):
        return "В ветке появились новые коммиты после показа — ничего не удалил."
    if busy_task(branch):
        return f"Сейчас идёт отложенная задача ({busy_task(branch)}) — удалю, когда закончится. Нажмите ещё раз потом."
    try:
        drop(branch, repo)
    except Exception as e:
        return f"⚠️ Не смог удалить ветку: {e}"
    return f"✖️ Отклонил: правки задачи удалены (коммит {sha[:8]})."


def checks(tree, server=True):
    """Проверки слитого кода. Возвращает "" или текст ошибки."""
    py = [f for f in git("ls-files", "-z", "*.py", cwd=tree).stdout.split("\0") if f]
    for f in py:
        try:
            compile(open(os.path.join(tree, f), encoding="utf-8").read(), f, "exec")
        except Exception as e:
            return f"не компилируется {f}: {e}"
    tests = sorted(f for f in py if re.fullmatch(r"bot/test_[^/]+\.py", f))
    for f in tests:
        p = subprocess.run([sys.executable, f], cwd=tree, capture_output=True, text=True, timeout=300)
        if p.returncode:
            return f"не прошла проверка {f}: " + (p.stderr or p.stdout).strip()[-500:]
    if server:   # что изменится на сервере и не правили ли там файлы в обход репозитория; ничего не трогает
        p = subprocess.run([sys.executable, os.path.join(tree, "deploy", "deploy.py"), "--check"],
                           capture_output=True, text=True, timeout=300)
        if p.returncode:
            return "deploy.py --check: " + (p.stdout + p.stderr).strip()[-500:]
    return ""


def publish(branch, sha, repo=REPO, server=True):
    """Слить ветку с main, проверить, отправить на GitHub. Возвращает (новый хэш main, "") или ("", текст ошибки).
    Ошибка до push — ничего не изменилось."""
    if not same(branch, sha, repo):
        return "", "ветка изменилась после показа или её уже нет. Новое сообщение с кнопками придёт после следующего запуска задачи"
    if git("rev-parse", "--abbrev-ref", "HEAD", cwd=repo).stdout.strip() != "main":
        return "", "репозиторий на сервере не на ветке main"
    if git("status", "--porcelain", "--untracked-files=no", cwd=repo).stdout.strip():
        return "", "в репозитории на сервере есть незакоммиченные правки"
    r = git("fetch", "-q", "origin", cwd=repo)
    if r.returncode:
        return "", "не достучался до GitHub: " + r.stderr.strip()[-200:]
    if git("merge-base", "--is-ancestor", "main", BASE, cwd=repo).returncode:
        return "", "в main на сервере есть коммиты, которых нет на GitHub"
    files, _, diff = changes(sha, repo)
    why = guard(files, diff)
    if why:
        return "", WARN + " Почему: " + "; ".join(why[:6])
    os.makedirs(TREES, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="selfdeploy-", dir=TREES)
    try:
        r = git("worktree", "add", "--detach", tmp, BASE, cwd=repo)
        if r.returncode:
            return "", "временная рабочая копия: " + r.stderr.strip()[-200:]
        r = git("merge", "--no-edit", "-m", f"Выкладка {branch} кнопкой из Telegram", sha, cwd=tmp)
        if r.returncode:
            git("merge", "--abort", cwd=tmp)
            return "", "ветка не сливается с main без конфликтов: " + (r.stdout + r.stderr).strip()[-300:]
        err = checks(tmp, server)
        if err:
            return "", err
        r = git("push", "origin", "HEAD:main", cwd=tmp)
        if r.returncode:
            return "", "GitHub не принял: " + r.stderr.strip()[-300:]
        return git("rev-parse", "HEAD", cwd=tmp).stdout.strip(), ""
    finally:
        git("worktree", "remove", "--force", tmp, cwd=repo)
        shutil.rmtree(tmp, ignore_errors=True)
        git("worktree", "prune", cwd=repo)


def launch():
    """deploy.py отдельной службой: перезапуск tg-bot его не убьёт. Возвращает "" или текст ошибки."""
    for f in (RC, LOG):
        try:
            os.remove(f)
        except OSError:
            pass
    sh = f"python3 {REPO}/deploy/deploy.py >{LOG} 2>&1; echo $? >{RC}"
    p = subprocess.run(["systemd-run", f"--unit=selfdeploy-{int(time.time())}", "--collect", "--quiet",
                        "--setenv=HOME=/root", "/bin/sh", "-c", sh], capture_output=True, text=True, timeout=60)
    if p.returncode:
        return (p.stderr or p.stdout).strip()[-300:] or "systemd-run не запустился"
    return ""


def _save(rec):
    if rec is None:
        try:
            os.remove(FILE)
        except OSError:
            pass
        return
    with open(FILE, "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False)


def start(branch, sha, rec, report, repo=REPO, server=True, run=launch):
    """«Выложить» в отдельном потоке. rec — куда сообщить итог (chat, thread, msg); report(rec, текст, ok).
    Возвращает строку владельцу сразу."""
    if busy_task(branch):
        return f"Сейчас идёт отложенная задача ({busy_task(branch)}) — выкладка перезапустит бота и прервёт её. Нажмите, когда придёт итог."
    if os.path.exists(FILE):
        return "Уже выкладываю — дождитесь итога."
    if not same(branch, sha, repo):
        return "Ветка изменилась после показа или её уже нет — выкладывать не стал."
    if not _busy.acquire(blocking=False):
        return "Уже выкладываю — дождитесь итога."

    def job():
        try:
            new, err = publish(branch, sha, repo, server)
            if err:
                return report(rec, f"⚠️ Не выложил, ничего не изменилось: {err}.", False)
            if same(branch, sha, repo):
                try:
                    drop(branch, repo)   # ветка уже в main
                except Exception:
                    pass
            _save({**rec, "sha": new, "t": time.time()})
            err = run()
            if err:
                _save(None)
                return report(rec, f"⚠️ Код в main на GitHub ({new[:8]}), но деплой не запустился: {err}\n\n"
                                   "Выложите с Mac или сайта: «деплой».", False)
            report(rec, f"🚀 Код в main ({new[:8]}), запустил деплой. Бот перезапустится — итог пришлю после старта.", False)
            watch(report)
        except Exception as e:
            report(rec, f"⚠️ Не выложил: {e}", False)
        finally:
            _busy.release()
    threading.Thread(target=job, daemon=True).start()
    return "⏳ Сливаю с main и проверяю — это до пары минут. Потом выложу и пришлю итог."


def result(rc, log):
    """Итог деплоя простыми словами: (текст, ok)."""
    tail = "\n".join(log.strip().split("\n")[-12:])
    if rc == 0:
        last = tail.split("\n")[-1] if tail else ""
        return "✅ Выложено. " + last, True
    return (f"⚠️ Код в main на GitHub, но деплой не прошёл (код {rc}). Сервер — на старой версии или выложен частично.\n\n"
            f"{tail}\n\nЧто делать: разобраться с Mac или сайта и запустить деплой вручную.", False)


def watch(report, wait=WAIT):
    """Дождаться конца деплоя и сообщить итог. Вызывается после запуска и при старте бота (resume)."""
    try:
        rec = json.load(open(FILE, encoding="utf-8"))
    except Exception:
        return
    end = time.time() + wait
    while time.time() < end and not os.path.exists(RC):
        time.sleep(3)
    time.sleep(1)   # deploy.py мог ещё дописывать журнал
    try:
        rc = int(open(RC).read().strip())
    except Exception:
        rc = None
    try:
        log = open(LOG, encoding="utf-8", errors="replace").read()
    except OSError:
        log = ""
    _save(None)
    if rc is None:
        return report(rec, f"⚠️ Не дождался конца деплоя за {wait // 60} минут. Проверьте с Mac или сайта: статус tg-bot и журнал деплоя.", False)
    text, ok = result(rc, log)
    report(rec, text, ok)


def resume(report):
    """При старте бота: выкладка шла (деплой перезапустил бота) — дождаться итога в фоне."""
    if os.path.exists(FILE):
        threading.Thread(target=watch, args=(report,), daemon=True).start()
