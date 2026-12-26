#!/usr/bin/env python3
"""Задачи для Mac-помощника из бота. Выполняет Mac дома (mac/mac_agent.py) через router_relay.py.

  mac_cmd.py ask "<задача>"   — узнать или подготовить (без обязательств): ответ Mac бот пришлёт отдельным сообщением
  mac_cmd.py do "<действие>"  — обязательство (записать, купить, отправить): владельцу придёт кнопка «✅ Выполнять»,
                                Mac сделает только после нажатия
  mac_cmd.py run <инструмент> [имя=значение …]
                              — готовое действие «Рук mini» (С-313): без нейросети на Mac, ответ сразу здесь.
                                Правки сами попросят у владельца кнопку. Список инструментов: mac_cmd.py tools
  mac_cmd.py status           — на связи ли Mac, что он сейчас делает

Задача — полный самостоятельный текст: Mac не видит переписку с ботом (что сделать, дата, время, мастер, услуга).
"""
import json, os, sys, urllib.error, urllib.request

URL = "http://127.0.0.1:8097"


TOOLS = """Инструменты «Рук mini» (Фото). Фильтры: from= to= (ГГГГ-ММ-ДД) year= person= (владелец — Я) album= keyword= label= name= title=
place= и признаки favorite=1 screenshot=1 burst=1 selfie=1 portrait=1 only-photos=1 only-movies=1
  photos_search <фильтры> [limit=50]                     — найти: uuid, дата, люди, метки
  photos_lists what=albums|persons|keywords|labels       — списки
  photos_sheet <фильтры> | uuids=a,b                     — лист-превью с номерами и номер подборки
  photos_export uuids=a,b | selection=<номер> [only=2,5] — копии JPEG, до 20
  photos_check                                           — есть ли доступ к «Фото»
  с кнопкой владельца: photos_album_add album=… | photos_keyword_add keyword=… | photos_favorite [off=1] — и uuids= или selection= [only=];
                       photos_delete selection=<номер> [only=2,5]"""


def call(path, data=None, timeout=15):
    req = urllib.request.Request(URL + path, data=None if data is None else json.dumps(data).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        return json.loads(urllib.request.urlopen(req, timeout=timeout).read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read() or b"{}")
    except OSError as e:
        return {"ok": False, "text": f"Служба связи с Mac на сервере не отвечает ({e})."}


def main():
    a = sys.argv[1:]
    if a[:1] == ["status"]:
        r = call("/mac/status")
        if "online" not in r:
            print(r.get("text", "Нет ответа."))
            return sys.exit(1)
        line = "💻 Mac на связи" if r["online"] else "💤 Mac не на связи (Mac выключен, без интернета или помощник не запущен)"
        if r.get("running"):
            line += f"; выполняет задачу {r['running']['min']} мин: {r['running']['text']}"
        if r.get("queued"):
            line += f"; в очереди ещё {r['queued']}"
        print(line)
        return
    if a[:1] == ["tools"]:
        return print(TOOLS)
    if a[:1] == ["run"] and len(a) > 1:
        bad = [x for x in a[2:] if "=" not in x]
        if bad:
            print(f"Аргумент «{bad[0]}» — нужен вид имя=значение.\n{TOOLS}")
            return sys.exit(2)
        args = dict(x.split("=", 1) for x in a[2:])
        r = call("/mac/enqueue", {"text": f"Руки mini: {a[1]} " + " ".join(a[2:]), "chat": os.environ.get("MAC_CHAT", ""),
                                  "src": "бот", "quiet": True, "ruki": {"tool": a[1], "args": args}})
        if r.get("ok"):
            r = call(f"/mac/wait?id={r['id']}&sec=100", timeout=115)
            if r.get("wait"):
                return print("Mac ещё работает; ответ придёт владельцу отдельным сообщением.")
        print(r.get("text") or "Пустой ответ.")
        for p in r.get("files") or []:
            print("SEND_FILE: " + p)
        return None if r.get("ok") else sys.exit(1)
    if a[:1] in (["ask"], ["do"]) and len(a) > 1:
        r = call("/mac/enqueue", {"text": " ".join(a[1:]), "chat": os.environ.get("MAC_CHAT", ""),
                                  "src": "бот", "confirm": a[0] == "do"})
        if r.get("confirm"):
            print(f"Задача {r['id']} ждёт подтверждения: владельцу в Telegram пришла кнопка «✅ Выполнять». "
                  "Mac выполнит только после нажатия; ответ придёт отдельным сообщением.")
            return
        if r.get("ok"):
            wait = f" Перед ней ещё {r['ahead']}." if r.get("ahead") else ""
            print(f"Задача {r['id']} отправлена на Mac.{wait} Ответ Mac бот пришлёт отдельным сообщением, обычно через 2–5 минут.")
            return
        print(r.get("text") or "Пустой ответ.")
        return sys.exit(1)
    print(__doc__)
    sys.exit(2)


if __name__ == "__main__":
    main()
