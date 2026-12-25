#!/bin/bash
# Подключить ChatGPT к командам «Диктовки Антон». Запускает владелец на сервере один раз: откроет ссылку и введёт код.
# Вход отдельный от бота: общий файл входа две программы сбивали бы друг другу.
set -e
D=/var/lib/private/diktovka; H="$D/codex"
[ -d "$D" ] || { echo "Служба diktovka ещё не запускалась"; exit 1; }
mkdir -p "$H"; chmod 700 "$H"
CODEX_HOME="$H" codex login --device-auth
chown -R --reference="$D" "$H"
systemctl restart diktovka
CODEX_HOME="$H" codex login status
