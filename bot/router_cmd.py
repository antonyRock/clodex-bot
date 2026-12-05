#!/usr/bin/env python3
"""Команды домашнему роутеру из бота. Выполняет Mac дома (mac/router_agent.py) через router_relay.py.

  router_cmd.py devices                      — кто в сети: имя, что это, адрес, ограничения
  router_cmd.py block <устройство> [мин]     — закрыть устройству интернет (на N минут или до снятия)
  router_cmd.py block <устройство> до 22:00  — закрыть до указанного времени
  router_cmd.py unblock <устройство>         — вернуть интернет
  router_cmd.py limit <устройство> <Мбит/с>  — ограничить скорость
  router_cmd.py unlimit <устройство>         — снять ограничение скорости
  router_cmd.py status                       — на связи ли Mac и какие ограничения действуют

<устройство> — MAC-адрес или часть имени: «телевизор», «ноутбук», «ПК» и т. п.
Если под имя подходит несколько устройств, ничего не меняется — в ответе список, надо уточнить.
"""
import json, sys, urllib.error, urllib.request

ACTIONS = {"devices", "block", "unblock", "limit", "unlimit", "status"}


def main():
    a = sys.argv[1:]
    if not a or a[0] not in ACTIONS:
        print(__doc__)
        sys.exit(2)
    req = urllib.request.Request("http://127.0.0.1:8097/enqueue",
                                 data=json.dumps({"action": a[0], "args": a[1:]}).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        r = json.loads(urllib.request.urlopen(req, timeout=60).read())
    except urllib.error.HTTPError as e:
        r = json.loads(e.read() or b"{}")
    except OSError as e:
        r = {"ok": False, "text": f"Служба связи с роутером на сервере не отвечает ({e})."}
    print(r.get("text") or "Пустой ответ.")
    sys.exit(0 if r.get("ok") else 1)


if __name__ == "__main__":
    main()
