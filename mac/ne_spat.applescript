-- «Не спать»: пока программа запущена, Mac не засыпает даже с закрытой крышкой,
-- и бот может управлять домашним роутером (агент ~/bin/router_agent_run.sh).
-- Закрыли программу (⌘Q или «Завершить» в Доке) — сон снова как обычно, агент остановлен.

on setSleep(v)
	try
		do shell script "/usr/bin/sudo -n /usr/bin/pmset -a disablesleep " & v
	on error
		do shell script "/usr/bin/pmset -a disablesleep " & v with administrator privileges
	end try
end setSleep

on run
	setSleep("1")
	do shell script "/usr/bin/pkill -f router_agent.py; /usr/bin/nohup $HOME/bin/router_agent_run.sh >/dev/null 2>&1 &"
	display notification "Mac не уснёт с закрытой крышкой. Бот управляет роутером." with title "Не спать ☕"
end run

on quit
	try
		do shell script "/usr/bin/pkill -f router_agent.py"
	end try
	try
		setSleep("0")
	end try
	display notification "Сон как обычно. Управление роутером из бота выключено." with title "Не спать — выключено"
	continue quit
end quit
