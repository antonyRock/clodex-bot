#!/bin/zsh
# Ставит на Mac дома (Mac mini) полный доступ к роутеру и сторожа роутера.
#   ~/bin/router             — полный доступ для Claude на этом Mac (router help)
#   ~/bin/router_watch.py    — сторож: служба ru.antonyrock.router-watch (launchd, всегда, перезапуск при падении)
#   ~/.config/router-watch.env — личные настройки (адрес сервера, MAC устройств для учёта); не в репозитории
# Повторный запуск безопасен: обновляет программы и перезапускает службу, настройки не трогает.
set -e
SRC="${0:A:h}"
BIN="$HOME/bin"
CONF="$HOME/.config/router-watch.env"
PLIST="$HOME/Library/LaunchAgents/ru.antonyrock.router-watch.plist"
mkdir -p "$BIN" "$HOME/.config" "$HOME/Library/Logs" "$HOME/Library/LaunchAgents"

cp "$SRC/router_agent.py" "$SRC/router.py" "$SRC/router_watch.py" "$BIN/"
chmod +x "$BIN/router.py" "$BIN/router_watch.py"
cat > "$BIN/router" <<'EOF'
#!/bin/zsh
[ -f "$HOME/.config/router-watch.env" ] && source "$HOME/.config/router-watch.env"
exec /usr/bin/python3 "$HOME/bin/router.py" "$@"
EOF
chmod +x "$BIN/router"

if [ ! -f "$CONF" ]; then
	cat > "$CONF" <<'EOF'
# Настройки сторожа роутера (router_watch.py). Значения секретов сюда не писать — они в файле доступов.
export ROUTER_URL="http://192.168.1.1"
export ROUTER_SSH="root@192.168.1.1"
export ROUTER_SSH_KEY="$HOME/.ssh/id_ed25519"
export ROUTER_RELAY="https://__DOMAIN__/api/router"
export MAC_RELAY="https://__DOMAIN__/api/mac"
export ROUTER_SECRETS="$HOME/Yandex.Disk.localized/Claude_AI/04_Системные файлы/06_Доступы/Доступы.md"
export ROUTER_DEVICES="$HOME/Yandex.Disk.localized/Claude_AI/02_Глубокий контекст/09_Быт_и_здоровье/05_Домашняя сеть — устройства.md"
export WATCH_REBOOT=0          # 1 — сторож сам перезагружает роутер (только с согласия владельца)
export ROUTER_ACTIVITY=""      # «Имя=MAC,MAC;Имя=MAC,hostname» — устройства для учёта
export ACTIVITY_OUT=""         # папка дневных сводок в базе
EOF
	echo "Создан $CONF — заполни его и запусти установку ещё раз."
	exit 0
fi

cat > "$BIN/router_watch_run.sh" <<'EOF'
#!/bin/zsh
source "$HOME/.config/router-watch.env"
exec /usr/bin/python3 "$HOME/bin/router_watch.py" >> "$HOME/Library/Logs/router-watch.log" 2>&1
EOF
chmod +x "$BIN/router_watch_run.sh"

cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
	<key>Label</key><string>ru.antonyrock.router-watch</string>
	<key>ProgramArguments</key><array><string>$BIN/router_watch_run.sh</string></array>
	<key>RunAtLoad</key><true/>
	<key>KeepAlive</key><true/>
	<key>ThrottleInterval</key><integer>30</integer>
</dict></plist>
EOF
launchctl bootout "gui/$(id -u)/ru.antonyrock.router-watch" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
sleep 5
launchctl print "gui/$(id -u)/ru.antonyrock.router-watch" | grep -E "state|pid" | head -3
tail -3 "$HOME/Library/Logs/router-watch.log"
