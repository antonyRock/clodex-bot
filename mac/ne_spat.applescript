-- «Не спать»: пока программа запущена, Mac не засыпает даже с закрытой крышкой.
-- Закрыли программу (⌘Q или «Завершить» в Доке) — сон снова как обычно.
-- (С 2026-12-05 агент роутера живёт на самом роутере.)
-- Пока программа запущена, работает и Mac-помощник (~/bin/mac_agent_run.sh → mac/mac_agent.py):
-- бот отдаёт ему задачи, которые с сервера не сделать (барбершоп, Авито). Закрыли — помощник выходит сам.

on setSleep(v)
	try
		do shell script "/usr/bin/sudo -n /usr/bin/pmset -a disablesleep " & v
	on error
		do shell script "/usr/bin/pmset -a disablesleep " & v with administrator privileges
	end try
end setSleep

on run
	setSleep("1")
	do shell script "/usr/bin/pkill -f mac_agent.py; /usr/bin/nohup $HOME/bin/mac_agent_run.sh >/dev/null 2>&1 &"
	display notification "Mac не уснёт с закрытой крышкой. Бот может давать задачи Mac." with title "Не спать ☕"
end run

on quit
	try
		do shell script "/usr/bin/pkill -f mac_agent.py"
	end try
	try
		setSleep("0")
	end try
	display notification "Сон как обычно. Задачи бота на Mac выключены." with title "Не спать — выключено"
	continue quit
end quit
