#!/bin/bash
# Ставит собранные «Руки mini» на Mac mini: bash postavit.sh <папка со «Руки mini.app»> [имя в ssh]
# Программа — /Applications, код действий — ~/bin/ruki_mini.py, запуск — LaunchAgent ru.antonyrock.ruki-mini.
# Адрес сервера берётся из ~/bin/mac_agent_run.sh на самом mini. Выключить: launchctl bootout gui/501/ru.antonyrock.ruki-mini
set -euo pipefail
SRC="${1:?папка с программой}"; H="${2:-mini}"; cd "$(dirname "$0")"
tar -C "$SRC" -cf - "Руки mini.app" | ssh "$H" 'rm -rf ~/Claude_кэш/ruki-mini && mkdir -p ~/Claude_кэш/ruki-mini && tar -C ~/Claude_кэш/ruki-mini -xf -'
ssh "$H" 'cat > ~/bin/ruki_mini.py.new' < ../ruki_mini.py
ssh "$H" bash -s <<'R'
set -euo pipefail
L=ru.antonyrock.ruki-mini; P=~/Library/LaunchAgents/$L.plist
/usr/bin/python3 -c "import ast,os;ast.parse(open(os.path.expanduser('~/bin/ruki_mini.py.new'),encoding='utf-8').read())"
launchctl bootout gui/$(id -u)/$L 2>/dev/null || true
mv ~/bin/ruki_mini.py.new ~/bin/ruki_mini.py
rm -rf "/Applications/Руки mini.app"; ditto ~/Claude_кэш/ruki-mini/"Руки mini.app" "/Applications/Руки mini.app"
eval "$(grep '^export ' ~/bin/mac_agent_run.sh)"
/usr/bin/python3 - "$P" <<'Y'
import os,plistlib,sys
h=os.path.expanduser("~")
plistlib.dump({"Label":"ru.antonyrock.ruki-mini","ProgramArguments":["/Applications/Руки mini.app/Contents/MacOS/RukiMini"],
 "RunAtLoad":True,"KeepAlive":True,"ProcessType":"Interactive",
 "EnvironmentVariables":{k:os.environ[k] for k in ("MAC_RELAY","CLAUDE_AI","ROUTER_SECRETS")},
 "StandardErrorPath":h+"/Library/Logs/ruki-mini.err.log"},open(sys.argv[1],"wb"))
Y
launchctl bootstrap gui/$(id -u) "$P"; sleep 3
codesign --verify --strict "/Applications/Руки mini.app" && echo "подпись цела"
launchctl print gui/$(id -u)/$L | grep -E "state =|pid ="; tail -2 ~/Library/Logs/ruki-mini.log; cat ~/Library/Logs/ruki-mini.err.log 2>/dev/null | tail -5
R
