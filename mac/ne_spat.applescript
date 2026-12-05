-- «Не спать»: пока программа запущена, Mac не засыпает даже с закрытой крышкой.
-- Закрыли программу (⌘Q или «Завершить» в Доке) — сон снова как обычно.
-- (С 2026-12-05 агент роутера живёт на самом роутере.)
-- Пока программа запущена, работает и Mac-помощник (~/bin/mac_agent_run.sh → mac/mac_agent.py):
-- бот отдаёт ему задачи, которые с сервера не сделать (барбершоп, Авито). Закрыли — помощник выходит сам.
-- Крышка закрыта — экран гасится (pmset displaysleepnow): с запретом сна macOS сама его не гасит,
-- экран светится под крышкой и греется (замечено 2026-12-05). Проверка раз в 3 с, повтор раз в 30 с, пока закрыта.

property lidTicks : -1 -- -1: крышка открыта; иначе — сколько проверок она уже закрыта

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

on idle
	try
		set closedNow to (do shell script "/usr/sbin/ioreg -r -k AppleClamshellState -d 1 | /usr/bin/grep -c '\"AppleClamshellState\" = Yes' || true") is not "0"
		if closedNow then
			set lidTicks to lidTicks + 1
			if lidTicks mod 10 is 0 then do shell script "/usr/bin/pmset displaysleepnow"
		else
			set lidTicks to -1
		end if
	end try
	return 3
end idle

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
