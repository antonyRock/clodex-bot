-- «Не спать»: пока программа запущена, Mac не засыпает даже с закрытой крышкой.
-- Закрыли программу (⌘Q или «Завершить» в Доке) — сон снова как обычно.
-- (С 2026-12-05 агент роутера живёт на самом роутере — для бота программа больше не нужна.)

on setSleep(v)
	try
		do shell script "/usr/bin/sudo -n /usr/bin/pmset -a disablesleep " & v
	on error
		do shell script "/usr/bin/pmset -a disablesleep " & v with administrator privileges
	end try
end setSleep

on run
	setSleep("1")
	display notification "Mac не уснёт с закрытой крышкой." with title "Не спать ☕"
end run

on quit
	try
		setSleep("0")
	end try
	display notification "Сон как обычно." with title "Не спать — выключено"
	continue quit
end quit
