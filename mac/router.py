#!/usr/bin/env python3
"""Полный доступ к домашнему роутеру Netcraze / Keenetic для Claude на Mac дома (не для бота).

Бот из Telegram управляет роутером только списком команд (router_agent.py): он читает чужие письма и тексты,
и полный доступ через него опасен. Эта программа — для агента, которому владелец дал полный контроль на своём Mac.

  router show <путь>            чтение через API роутера: show/version, show/ip/hotspot, show/media, show/log …
  router cli "<команда>" …      любые команды CLI роутера (как в его командной строке); несколько — по очереди
  router save                   сохранить настройки роутера (system configuration save)
  router backup [файл]          копия текущих настроек в ~/Claude_кэш/сеть/hopper_config_<дата-время>.txt
  router ssh "<команда>"        команда в Entware на флешке роутера (по SSH, ключ этого Mac)
  router reboot                 перезагрузить роутер (интернет дома пропадёт на 2–3 минуты)

Перед изменением настроек — router backup. Опасные команды (сброс к заводским, смена пароля входа, удалённый доступ
из интернета) — только по прямому слову владельца.

Настройки — те же переменные окружения, что у router_agent.py (ROUTER_URL, ROUTER_SECRETS), плюс:
  ROUTER_SSH      адрес для SSH, по умолчанию root@192.168.1.1
  ROUTER_SSH_KEY  ключ, по умолчанию ~/.ssh/id_ed25519
"""
import json, os, subprocess, sys, time, urllib.request

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import router_agent as ra  # noqa: E402  вход в API роутера и пароль из файла доступов

SSH = os.environ.get("ROUTER_SSH", "root@192.168.1.1")
SSH_KEY = os.path.expanduser(os.environ.get("ROUTER_SSH_KEY", "~/.ssh/id_ed25519"))
BACKUPS = os.path.expanduser("~/Claude_кэш/сеть")


def cli_raw(*commands):
    """Команды CLI роутера; ответ роутера как есть (список по командам)."""
    body = json.dumps([{"parse": c} for c in commands]).encode()
    return ra.R._call(urllib.request.Request(ra.ROUTER + "/rci/", data=body, headers={"Content-Type": "application/json"}))


def running_config():
    return "\n".join(cli_raw("show running-config")[0]["parse"].get("message", []))


def backup(path=""):
    os.makedirs(BACKUPS, exist_ok=True)
    path = path or os.path.join(BACKUPS, time.strftime("hopper_config_%Y-%m-%d_%H-%M.txt"))
    with open(path, "w", encoding="utf-8") as f:
        f.write(running_config())
    return path


def ssh(command, timeout=30):
    return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "IdentitiesOnly=yes",
                           "-i", SSH_KEY, SSH, command], capture_output=True, text=True, timeout=timeout)


def reboot():
    cli_raw("system reboot")


def main(a):
    if not a or a[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    cmd, rest = a[0], a[1:]
    if cmd == "show":
        print(json.dumps(ra.R.get(rest[0] if rest else "show/version"), ensure_ascii=False, indent=1))
    elif cmd == "cli":
        res = cli_raw(*rest)
        bad = 0
        for c, r in zip(rest, res):
            p = r.get("parse") or {}
            for s in p.get("status", []):
                bad += s.get("status") == "error"
                print(f"{c} → {s.get('status')}: {s.get('message')}")
            if "message" in p and isinstance(p["message"], list):
                print("\n".join(p["message"]))
            elif not p.get("status"):
                print(f"{c} →", json.dumps(p, ensure_ascii=False, indent=1))
        return 1 if bad else 0
    elif cmd == "save":
        cli_raw("system configuration save")
        print("сохранено")
    elif cmd == "backup":
        print(backup(rest[0] if rest else ""))
    elif cmd == "ssh":
        r = ssh(" ".join(rest))
        sys.stdout.write(r.stdout)
        sys.stderr.write(r.stderr)
        return r.returncode
    elif cmd == "reboot":
        print("копия настроек:", backup())
        reboot()
        print("роутер перезагружается")
    else:
        print(f"Не знаю «{cmd}». router help — список.")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
