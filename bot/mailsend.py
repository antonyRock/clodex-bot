"""Письма из бота: разбор блока EMAIL_DRAFT, вложения, карточка черновика, сборка письма.

Блок от агента:
  EMAIL_DRAFT
  To: адрес
  Subject: тема
  In-Reply-To: <Message-ID>     (необязательно)
  File: /абсолютный/путь        (необязательно, до MAX_FILES строк)
  ---
  текст письма
  END_EMAIL

Вложения — только существующие файлы из папки Claude_AI (не из доступов и не из скрытых папок),
не больше MAX_FILES штук и MAX_TOTAL вместе. В черновике запоминается отпечаток каждого файла:
после «да» уходит ровно то, что было показано, а изменившийся файл письмо останавливает.
Сеть и Telegram здесь не нужны — проверка: python3 bot/test_mailsend.py
"""
import hashlib, mimetypes, os, re
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

WORKDIR = "__WORKDIR__"
MAX_FILES = 5
MAX_TOTAL = 20 * 1024 * 1024   # Gmail принимает до 25 МБ вложений; запас на перекодировку
SECRET = ("06_Доступы",)       # отсюда файлы не прикладываются
BLOCK_RE = re.compile(r"EMAIL_DRAFT\s*\n(.*?)\n---\n(.*?)\nEND_EMAIL", re.S)
SYSTEM_NOTE = "File: /абсолютный/путь (необязательно: вложение из папки Claude_AI, по строке на файл, до 5 файлов, вместе до 20 МБ)\n"


def mb(n):
    """Размер по-человечески: 340 КБ, 1,2 МБ."""
    if n < 1024 * 1024:
        return f"{max(1, round(n / 1024))} КБ"
    return f"{n / 1024 / 1024:.1f} МБ".replace(".", ",")


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def check_files(paths):
    """(вложения, ошибка). Вложение — {"path", "name", "size", "sha"}; при ошибке список пустой."""
    paths = [p for p in dict.fromkeys(p.strip() for p in paths) if p]   # повторы — один раз
    if len(paths) > MAX_FILES:
        return [], f"вложений {len(paths)}, можно не больше {MAX_FILES}"
    root = os.path.realpath(WORKDIR)
    out, total = [], 0
    for p in paths:
        name = os.path.basename(p)
        real = os.path.realpath(p)
        parts = os.path.relpath(real, root).split(os.sep)
        if not os.path.isabs(p) or not real.startswith(root + os.sep) or any(x in SECRET or x.startswith(".") for x in parts):
            return [], f"файл «{name}» приложить нельзя: только из папки Claude_AI и не из доступов"
        if not os.path.isfile(real):
            return [], f"файл не найден: {name}"
        size = os.path.getsize(real)
        total += size
        out.append({"path": real, "name": os.path.basename(real), "size": size, "sha": _sha(real)})
    if total > MAX_TOTAL:
        return [], f"вложения вместе {mb(total)}, можно не больше {mb(MAX_TOTAL)}"
    return out, None


def extract(text):
    """(текст без блока, черновик или None, ошибка вложений или None)."""
    m = BLOCK_RE.search(text)
    if not m:
        return text, None, None
    head = m.group(1)
    hdr = dict(re.findall(r"^(To|Subject|In-Reply-To):\s*(.*?)\s*$", head, flags=re.M))
    files, err = check_files(re.findall(r"^File:\s*(.+?)\s*$", head, flags=re.M))
    draft = {"to": hdr.get("To", ""), "subject": hdr.get("Subject", ""),
             "reply_to": hdr.get("In-Reply-To", ""), "body": m.group(2).strip(), "files": files}
    return (text[:m.start()] + text[m.end():]).strip(), draft, err


def card(d):
    """Текст карточки черновика в Telegram."""
    files = d.get("files") or []
    att = ""
    if files:
        att = (f"\n📎 Вложения ({len(files)}, вместе {mb(sum(f['size'] for f in files))}):\n"
               + "\n".join(f"• {f['name']} — {mb(f['size'])}" for f in files) + "\n")
    return (f"📧 Черновик письма\nКому: {d['to']}\nТема: {d['subject']}\n{att}\n{d['body']}\n\n"
            "Отправить? Ответьте «да». «нет» — отменить. Или напишите, что исправить.")


def build(d, name, addr):
    """Письмо по черновику. ValueError — если вложение пропало или изменилось после показа."""
    msg = EmailMessage()
    msg["From"] = formataddr((name, addr))
    msg["To"] = d["to"]
    msg["Subject"] = d["subject"]
    msg["Message-ID"] = make_msgid(domain=addr.rpartition("@")[2] or None)
    if d.get("reply_to"):
        msg["In-Reply-To"] = d["reply_to"]
        msg["References"] = d["reply_to"]
    msg.set_content(d["body"])
    for f in d.get("files") or []:
        if not os.path.isfile(f["path"]) or _sha(f["path"]) != f["sha"]:
            raise ValueError(f"файл «{f['name']}» изменился или пропал после показа черновика")
        ctype, enc = mimetypes.guess_type(f["name"])
        if not ctype or enc:
            ctype = "application/octet-stream"
        main, sub = ctype.split("/", 1)
        with open(f["path"], "rb") as fh:
            msg.add_attachment(fh.read(), maintype=main, subtype=sub, filename=f["name"])
    return msg
