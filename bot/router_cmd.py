#!/usr/bin/env python3
"""Команды домашнему роутеру из бота. Выполняет агент дома (router_agent.py на роутере) через router_relay.py.

  router_cmd.py devices                      — кто в сети: имя, что это, адрес, ограничения
  router_cmd.py block <устройство> [мин]     — закрыть устройству интернет (на N минут или до снятия)
  router_cmd.py block <устройство> до 22:00  — закрыть до указанного времени
  router_cmd.py unblock <устройство>         — вернуть интернет
  router_cmd.py limit <устройство> <Мбит/с>  — ограничить скорость
  router_cmd.py unlimit <устройство>         — снять ограничение скорости
  router_cmd.py status                       — на связи ли агент и какие ограничения действуют
  router_cmd.py uroki on|off <устройство>    — режим уроков: устройству открыты только разрешённые сайты
  router_cmd.py uroki add|del <сайт>         — разрешить / убрать сайт (с поддоменами)
  router_cmd.py uroki list | log [N]         — список сайтов и устройств; что пытались открыть в режиме
  router_cmd.py watch on|off <устройство>    — следить, какие сайты открывает устройство: YouTube — сообщением владельцу
  router_cmd.py watch list                   — за какими устройствами слежу
  router_cmd.py history <устройство> [мин]   — какие сайты открывало устройство за последние N минут (по умолчанию 20)

<устройство> — MAC-адрес или часть имени: «телевизор», «ноутбук», «ПК» и т. п.
Если под имя подходит несколько устройств, ничего не меняется — в ответе список, надо уточнить.
"""
import json, os, re, sys, time, urllib.error, urllib.request

ACTIONS = {"devices", "block", "unblock", "limit", "unlimit", "status", "uroki", "watch", "history"}
WORKDIR = os.environ.get("AGENT_WORKDIR") or "__WORKDIR__"
DEVICES = os.path.join(WORKDIR, "02_Глубокий контекст/09_Быт_и_здоровье/05_Домашняя сеть — устройства.md")


def device_table():
    """MAC → [имя, что это, чьё] из таблицы устройств в досье — агенту на роутере для понятных имён."""
    out = {}
    try:
        for line in open(DEVICES, encoding="utf-8"):
            c = [x.strip() for x in line.strip().strip("|").split("|")]
            if len(c) >= 5 and c[4].split() and re.fullmatch(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", c[4].split()[0].lower()):
                out[c[4].split()[0].lower()] = [c[0], c[1], c[2]]
    except OSError:
        pass
    return out


def main():
    a = sys.argv[1:]
    if not a or a[0] not in ACTIONS:
        print(__doc__)
        sys.exit(2)
    req = urllib.request.Request("http://127.0.0.1:8097/enqueue",
                                 data=json.dumps({"action": a[0], "args": a[1:], "devices": device_table(),
                                                  "tz": time.localtime().tm_gmtoff}, ensure_ascii=False).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        r = json.loads(urllib.request.urlopen(req, timeout=75).read())
    except urllib.error.HTTPError as e:
        r = json.loads(e.read() or b"{}")
    except OSError as e:
        r = {"ok": False, "text": f"Служба связи с роутером на сервере не отвечает ({e})."}
    print(r.get("text") or "Пустой ответ.")
    sys.exit(0 if r.get("ok") else 1)


if __name__ == "__main__":
    main()
