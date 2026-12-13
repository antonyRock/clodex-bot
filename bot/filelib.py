"""Команда «файлы» в боте: последние файлы (присланные владельцем и отправленные ботом) и поиск по слову в названии.

Журнал файлов — files.jsonl в папке бота: бот пишет строку при каждом скачивании из Telegram и каждой отправке файла.
Агент потом раскладывает файлы по папкам — если файла нет на старом месте, он ищется по имени во всей папке Claude_AI.
Кнопка под списком присылает файл; номера кнопок — в files_buttons.json (последние 200).
"""
import json
import os
import re
import time
import uuid

BASE = "/root/tg-bot"
LOG = f"{BASE}/files.jsonl"
BUTTONS = f"{BASE}/files_buttons.json"
SKIP_DIRS = {"node_modules", "__pycache__", "03_Копии для чтения", "venv", "06_Доступы"}
WORDS = {"файлы", "мои файлы", "последние файлы"}
SEARCH_RE = re.compile(r"^\s*(?:/files\s+|файлы\s*:\s*|найди\s+файлы?\s+|найти\s+файлы?\s+)(.+?)[.!?]?\s*$", re.I)
STOP = {"по", "про", "о", "об", "с", "со", "для", "из"}


def note(path, how):
    """how: «прислал» (владелец) или «отправил» (бот)."""
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": time.time(), "path": path, "how": how}, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _walk(workdir, md=False):
    for dp, dirs, files in os.walk(workdir):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in SKIP_DIRS]
        for f in files:
            if not f.startswith(".") and not f.endswith(".tmp") and (md or not f.endswith(".md")):
                yield os.path.join(dp, f)


def locate(path, workdir):
    """Файл на месте → путь; переложен → ищем по имени (самый свежий); нет → None."""
    if os.path.isfile(path):
        return path
    name = os.path.basename(path)
    hits = [p for p in _walk(workdir, md=True) if os.path.basename(p) == name]
    return max(hits, key=os.path.getmtime) if hits else None


def recent(workdir, n=10):
    """Последние n разных файлов из журнала: [(путь, как, время)]."""
    try:
        rows = [json.loads(l) for l in open(LOG, encoding="utf-8").read().splitlines()[-500:] if l.strip()]
    except (OSError, ValueError):
        rows = []
    out, seen = [], set()
    for r in reversed(rows):
        name = os.path.basename(r.get("path", ""))
        if not name or name in seen:
            continue
        seen.add(name)
        p = locate(r["path"], workdir)
        if p:
            out.append((p, r.get("how", ""), r.get("t", 0)))
        if len(out) >= n:
            break
    return out


def search(workdir, word, n=10):
    """Файлы, в названии которых есть все слова запроса (без учёта регистра), свежие первыми."""
    words = [w for w in re.split(r"\s+", word.lower()) if w and w not in STOP]
    if not words:
        return []
    hits = [p for p in _walk(workdir) if all(w in os.path.basename(p).lower() for w in words)]
    hits.sort(key=os.path.getmtime, reverse=True)
    return hits[:n]


def button_id(path):
    try:
        d = json.load(open(BUTTONS, encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    k = uuid.uuid4().hex[:8]
    d[k] = path
    d = dict(list(d.items())[-200:])
    tmp = BUTTONS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
    os.replace(tmp, BUTTONS)
    return k


def path_of(k):
    try:
        return json.load(open(BUTTONS, encoding="utf-8")).get(k)
    except (OSError, ValueError):
        return None


def label(path, how="", t=0):
    name = os.path.basename(path)
    name = name if len(name) <= 40 else name[:28] + "…" + name[-10:]
    icon = "📥" if how == "прислал" else "📤" if how == "отправил" else "📄"
    when = time.strftime("%d.%m", time.localtime(t or os.path.getmtime(path)))
    return f"{icon} {name} · {when}"
