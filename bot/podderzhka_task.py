#!/usr/bin/env python3
"""Задачи из бота поддержки → единая база задач. Запускает systemd (podderzhka-task.path), когда владелец нажал «Поставить задачу».

Ящик наполняет служба, которой может писать кто угодно, поэтому файлу не верим: проверяем вид, длину и берём только суть и заметку.
Пишет та же команда, что у приложений (clodex_tools.task_add): номер, формат, поиск дубля и пересборка пультов — её. Без сети.
"""
import json, os, re, stat, sys

BOX = os.environ.get("SUPPORT_BOX", "/var/lib/private/podderzhka/zadachi")
DONE = os.environ.get("SUPPORT_DONE", "/var/lib/private/podderzhka/zadachi-itog")
PROJECTS = {"diktovka": ("личные", "voice"), "clodex": ("система", "chats"), "doctor": ("личные", "app")}      # программа → сфера и код проекта; не названа — без проекта


def read(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, encoding="utf-8") as f:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("не файл")
        x = json.loads(f.read(20_000))
    title, note = (re.sub(r"[\s·]+", " ", str(x[k])).strip() for k in ("title", "note"))
    return title[:110], note[:600], *PROJECTS.get(str(x.get("prog", "diktovka")), ("личные", "—"))      # до общего бота поля «prog» не было


def main(add):
    for f in sorted(os.listdir(BOX)):
        p = os.path.join(BOX, f)
        if not re.fullmatch(r"\d{1,9}\.json", f):
            os.remove(p) if not os.path.isdir(p) else None
            continue
        try:
            title, note, sphere, project = read(p)
            out = {"ok": True, "text": add(title, sphere, project=project, note=note, source="бот поддержки, кнопка «Поставить задачу»").lstrip("✅ ").split("\n")[0]}
        except Exception as e:
            out = {"ok": False, "text": str(e)[:250] or type(e).__name__}
        os.remove(p)      # и при ошибке: иначе systemd запускал бы нас по кругу; причина — на карточке
        os.makedirs(DONE, exist_ok=True)
        own, tmp, to = os.stat(BOX), os.path.join(os.path.dirname(DONE), ".itog-" + f), os.path.join(DONE, f)
        with open(tmp, "w", encoding="utf-8") as h:
            json.dump(out, h, ensure_ascii=False)
        for x in (DONE, tmp):
            os.chown(x, own.st_uid, own.st_gid)      # служба бота должна суметь прочитать и удалить
        os.replace(tmp, to)
        print(f, "записана" if out["ok"] else "не записана")


if __name__ == "__main__":
    sys.path.insert(0, "/root/clodex-mcp")
    import clodex_tools
    main(clodex_tools.task_add)
