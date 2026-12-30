#!/usr/bin/env python3
"""Выложить код из репозитория на сервер.

deploy.py            — забрать свежий код с GitHub, подставить настройки, разложить по местам
deploy.py --check    — только показать, что изменится (ничего не трогает)
deploy.py --no-pull  — без git pull (выложить то, что сейчас в папке репозитория)
deploy.py --force    — выложить, даже если файл на сервере правили в обход репозитория

Настройки (имя, почта, пути) — в /root/.config/agent-settings.json, не в репозитории.
Перед заменой старые файлы копируются в /root/agent-backup/<время>/.
Откат: git -C <репозиторий> checkout <коммит> && deploy.py --no-pull, затем git checkout main.
"""
import hashlib, json, os, re, shutil, subprocess, sys, tempfile, time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETTINGS = os.environ.get("AGENT_SETTINGS", "/root/.config/agent-settings.json")
BACKUP = "/root/agent-backup"
MANIFEST = "/root/.config/agent-deploy.json"   # что выложено в прошлый раз: путь → хэш
TARGETS = {                                      # папка репозитория → место на сервере
    "bot": "/root/tg-bot",
    "auth": "/root/brain-auth",
    "night": "/root/night",
    "bin": "/usr/local/bin",
    "clodex-mcp": "/root/clodex-mcp",
    "tgread": "/root/tg-reader",
    "nginx": "/etc/nginx/sites-available",
    "systemd": "/etc/systemd/system",
}
RENAME = {"nginx/brain.conf": "brain"}


def h(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest() if os.path.exists(path) else None


def run(*cmd):
    print("$", " ".join(cmd))
    subprocess.run(cmd, check=True)


def setup_mcp(reinstall):
    """MCP Clodex: окружение Python и запуск службы. Служба стартует только когда есть файл ключей —
    его создаёт человек (GitHub OAuth App и секреты), код этого не делает."""
    venv = "/root/clodex-mcp/venv"
    if not os.path.exists(venv + "/bin/python"):
        run(sys.executable, "-m", "venv", venv)
        reinstall = True
    if reinstall:
        run(venv + "/bin/pip", "install", "--quiet", "-r", "/root/clodex-mcp/requirements.txt")
    if os.path.exists("/root/.config/clodex-mcp.env"):
        run("systemctl", "enable", "clodex-mcp")
        run("systemctl", "restart", "clodex-mcp")
    else:
        print("MCP: нет /root/.config/clodex-mcp.env — служба clodex-mcp не запущена (ждёт ключей).")
    if os.path.exists("/root/.config/clodex-tasks.env"):    # узкий вход для запланированных задач (тот же код базы)
        run("systemctl", "enable", "clodex-tasks")
        run("systemctl", "restart", "clodex-tasks")
    else:
        print("MCP: нет /root/.config/clodex-tasks.env — служба clodex-tasks не запущена (ждёт ключа).")


def setup_tgread():
    """Чтение Telegram владельца: окружение с Telethon и таймеры. Таймеры включаются, только когда есть сеанс —
    его создаёт вход с участием человека (login.py, код из Telegram), код этого не делает."""
    venv = "/root/tg-reader/venv"
    if not os.path.exists(venv + "/bin/python"):
        run(sys.executable, "-m", "venv", venv)
        run(venv + "/bin/pip", "install", "--quiet", "telethon")
    if os.path.exists("/root/.telegram-session/owner.session"):
        for t in ("tg-collect.timer", "tg-review.timer", "tg-evening.timer", "tg-fpv-news.timer"):
            run("systemctl", "enable", "--now", t)
    else:
        print("Telegram: нет сеанса /root/.telegram-session/owner.session — таймеры сбора не включены (нужен вход).")


def main():
    args = set(sys.argv[1:])
    if "--no-pull" not in args and "--check" not in args:
        me = os.path.abspath(__file__)
        before = h(me)
        run("git", "-C", REPO, "pull", "--ff-only")
        if h(me) != before:   # pull обновил сам deploy.py — дальше выкладывает новая версия, иначе её новые шаги пропустятся
            print("deploy.py обновился — продолжаю новой версией", flush=True)   # без flush вывод до execv теряется
            os.execv(sys.executable, [sys.executable, me, "--no-pull"] + sys.argv[1:])
    commit = subprocess.run(["git", "-C", REPO, "rev-parse", "--short", "HEAD"],
                            capture_output=True, text=True).stdout.strip()
    out = tempfile.mkdtemp(prefix="agent-render-")
    run(sys.executable, os.path.join(REPO, "deploy", "render.py"), SETTINGS, out)

    old = json.load(open(MANIFEST)) if os.path.exists(MANIFEST) else {}
    changes, drift = [], []
    for part, target in TARGETS.items():
        for dp, _, files in os.walk(os.path.join(out, part)):
            for f in files:
                rel = os.path.relpath(os.path.join(dp, f), out)
                inner = RENAME.get(rel, os.path.relpath(rel, part))
                dst = os.path.join(target, inner)
                new_h, cur_h = h(os.path.join(out, rel)), h(dst)
                if new_h == cur_h:
                    continue
                if dst in old and cur_h is not None and cur_h != old[dst]:
                    drift.append(dst)
                changes.append((rel, dst))

    if not changes:
        print(f"Нечего выкладывать: на сервере уже {commit}.")
        return
    print(f"Изменится файлов: {len(changes)} (коммит {commit})")
    for rel, dst in changes:
        print("  ", dst)
    if drift and "--force" not in args:
        print("\nСТОП: эти файлы правили на сервере в обход репозитория — перенесите правку в репозиторий:")
        for d in drift:
            print("  ", d)
        sys.exit(2)
    if "--check" in args:
        return

    bk = os.path.join(BACKUP, time.strftime("%Y-%m-%d_%H%M%S"))
    for rel, dst in changes:
        if os.path.exists(dst):
            os.makedirs(os.path.dirname(bk + dst), exist_ok=True)
            shutil.copy2(dst, bk + dst)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(os.path.join(out, rel), dst)
        old[dst] = h(dst)
    os.makedirs(os.path.dirname(MANIFEST), exist_ok=True)
    json.dump(old, open(MANIFEST, "w"), indent=1)
    print("Старые версии:", bk)

    parts = {rel.split("/")[0] for rel, _ in changes}
    if "systemd" in parts:
        run("systemctl", "daemon-reload")
    if "nginx" in parts:
        run("nginx", "-t")
        run("systemctl", "reload", "nginx")
    if "auth" in parts:
        run("systemctl", "restart", "brain-auth")
    if "clodex-mcp" in parts or any(rel.endswith(("clodex-mcp.service", "clodex-tasks.service")) for rel, _ in changes):
        setup_mcp(any(rel.startswith("clodex-mcp/requirements") for rel, _ in changes))
    if any(rel.endswith(("health_ingest.py", "health-ingest.service")) for rel, _ in changes):
        run("systemctl", "enable", "health-ingest")
        run("systemctl", "restart", "health-ingest")
    if any(rel.endswith(("router_relay.py", "router-relay.service")) for rel, _ in changes):
        run("systemctl", "enable", "router-relay")   # связь бота с домашним роутером через Mac дома
        run("systemctl", "restart", "router-relay")
    if any(rel.endswith(("doctor_stats.py", "doctor-stats.service")) for rel, _ in changes):
        run("systemctl", "enable", "doctor-stats")
        run("systemctl", "restart", "doctor-stats")
    if any(rel.endswith(("bot/diktovka.py", "diktovka.service")) for rel, _ in changes):
        if os.path.exists("/root/.config/diktovka.token"):    # команды для «Диктовки Антон» на iPhone
            run("systemctl", "enable", "diktovka")
            run("systemctl", "restart", "diktovka")
        else:
            print("Диктовка: нет /root/.config/diktovka.token — служба diktovka не запущена (ждёт ключа).")
    if any(rel.endswith(("bot/diktovka.py", "diktovka_agent.py", "diktovka-agent.service")) for rel, _ in changes) and os.path.exists("/root/.config/diktovka.token"):
        run("systemctl", "enable", "diktovka-agent")    # кнопка «Агент»: читает базу, пишет только ответ
        run("systemctl", "restart", "diktovka-agent")
    if any(rel.endswith(("dacha_http.py", "dacha-http.service")) for rel, _ in changes):
        if os.path.exists("/root/.config/dacha.token"):    # кнопки отопления на iPhone
            run("systemctl", "enable", "dacha-http")
            run("systemctl", "restart", "dacha-http")
        else:
            print("Дача: нет /root/.config/dacha.token — служба dacha-http не запущена (ждёт ключа).")
    if any(rel.endswith(("dom-climate.timer", "dom-climate.service", "dom.py")) for rel, _ in changes) \
            and os.path.exists("/root/.config/yandex-dom.env"):
        run("systemctl", "enable", "--now", "dom-climate.timer")   # умный дом: ночная температура в спальне
    if any(rel.endswith(("dacha-dogon.timer", "dacha-dogon.service")) for rel, _ in changes):
        run("systemctl", "enable", "--now", "dacha-dogon.timer")   # отопление: режим тем реле, что были не в сети
    if any(rel.endswith("diktovka-diary.path") for rel, _ in changes) and os.path.exists("/root/.config/diktovka.token"):
        run("systemctl", "enable", "diktovka-diary.path")    # дневник диктовок с iPhone
        run("systemctl", "restart", "diktovka-diary.path")
    if any(rel.endswith(("podderzhka.py", "podderzhka.service", "podderzhka-task.path")) for rel, _ in changes):
        if os.path.exists("/root/.config/podderzhka.token"):    # бот поддержки: один на все программы
            run("systemctl", "enable", "podderzhka", "podderzhka-task.path")
            run("systemctl", "restart", "podderzhka", "podderzhka-task.path")
        else:
            print("Поддержка: нет /root/.config/podderzhka.token — служба podderzhka не запущена (ждёт ключа).")
    if any(rel.endswith(("vpn_stats.py", "vpn-stats.timer", "vpn-stats.service")) for rel, _ in changes) \
            and os.path.exists("/usr/local/bin/xray"):
        run("systemctl", "enable", "--now", "vpn-stats.timer")   # статистика VPN — только если стоит Xray
    if any(rel.endswith(("ai-news.timer", "ai-news.service")) for rel, _ in changes):
        run("systemctl", "enable", "--now", "ai-news.timer")   # новости ИИ в 11:00
    if any(rel.endswith(("golos-news.timer", "golos-news.service")) for rel, _ in changes):
        run("systemctl", "enable", "--now", "golos-news.timer")   # новости о голосе — 11:20, только при находке
    if any(rel.endswith(("meet-nudge.timer", "meet-nudge.service")) for rel, _ in changes):
        run("systemctl", "enable", "--now", "meet-nudge.timer")   # встречи: повестка до, итоги после — 10:00 и 19:00
    if any(rel.endswith(("suggest.timer", "suggest.service")) for rel, _ in changes):
        run("systemctl", "enable", "--now", "suggest.timer")   # агент предложений — 13:00
    if "tgread" in parts or any(re.search(r"tg-(collect|review|evening|fpv-news)\.", rel) for rel, _ in changes):
        setup_tgread()
    if "bot" in parts or "systemd" in parts:
        run("systemctl", "restart", "tg-bot")   # остальные скрипты запускаются таймерами — подхватят сами
    time.sleep(3)
    state = subprocess.run(["systemctl", "is-active", "tg-bot"], capture_output=True, text=True).stdout.strip()
    print(f"Готово: {commit}. tg-bot — {state}.")
    if state != "active":
        sys.exit(1)


if __name__ == "__main__":
    main()
