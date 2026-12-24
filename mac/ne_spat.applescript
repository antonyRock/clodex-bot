-- «Не спать»: пока программа запущена, Mac не засыпает даже с закрытой крышкой, агенты продолжают работать.
-- Закрыли программу (⌘Q или «Завершить» в Доке) — сон снова как обычно.
-- Больше ничего не делает: Mac-помощник бота с 2026-12-22 живёт на Mac mini, отсюда убран 2026-12-24.
-- Крышка закрыта — экран гасится (pmset displaysleepnow): с запретом сна macOS сама его не гасит,
-- экран светится под крышкой и греется (замечено 2026-12-05). Проверка раз в 3 с, повтор раз в 30 с, пока закрыта.
-- Крышку открыли — сообщение, сколько она была закрыта и не засыпал ли Mac (по kern.sleeptime — времени последнего сна).

property closedAt : "" -- когда закрыли крышку (секунды, текстом: большие числа AppleScript портит); "" — открыта
property lidTicks : 0

on setSleep(v)
	try
		do shell script "/usr/bin/sudo -n /usr/bin/pmset -a disablesleep " & v
	on error
		do shell script "/usr/bin/pmset -a disablesleep " & v with administrator privileges
	end try
end setSleep

on sleepIsOff()
	return (do shell script "/usr/bin/pmset -g | /usr/bin/awk '/SleepDisabled/ {print $2}'") is "1"
end sleepIsOff

on lidIsClosed()
	return (do shell script "/usr/sbin/ioreg -r -k AppleClamshellState -d 1 | /usr/bin/grep -c '\"AppleClamshellState\" = Yes' || true") is not "0"
end lidIsClosed

-- Включить запрет сна и сказать, что получилось на самом деле
on turnOn()
	try
		if not sleepIsOff() then setSleep("1")
	end try
	if sleepIsOff() then
		display notification "Можно закрывать крышку: агенты продолжат работать." with title "Не спать ☕ включено"
	else
		display alert "Не спать: не получилось" message "Запрет сна не включился. С закрытой крышкой Mac уснёт." as critical
		quit
	end if
end turnOn

on lidReport(startedAt)
	set mins to do shell script "echo $(( ($(/bin/date +%s) - " & startedAt & ") / 60 ))"
	set slept to (do shell script "[ $(/usr/sbin/sysctl -n kern.sleeptime | /usr/bin/awk '{print $4+0}') -ge " & startedAt & " ] && echo yes || echo no") is "yes"
	if mins is "0" then set mins to "меньше 1"
	if slept then
		display notification "Крышка была закрыта " & mins & " мин, и Mac уходил в сон. Проверьте агентов." with title "Не спать ⚠️ Mac засыпал"
	else
		display notification "Крышка была закрыта " & mins & " мин, всё это время Mac работал." with title "Не спать ✅ Mac не спал"
	end if
end lidReport

on run
	set closedAt to ""
	set lidTicks to 0
	turnOn()
end run

-- Нажали значок ещё раз, пока программа открыта
on reopen
	turnOn()
end reopen

on idle
	try
		if lidIsClosed() then
			if closedAt is "" then
				set closedAt to do shell script "/bin/date +%s"
				set lidTicks to 0
			end if
			if lidTicks mod 10 is 0 then do shell script "/usr/bin/pmset displaysleepnow"
			set lidTicks to lidTicks + 1
		else if closedAt is not "" then
			set startedAt to closedAt
			set closedAt to ""
			lidReport(startedAt)
		end if
	end try
	return 3
end idle

on quit
	try
		setSleep("0")
	end try
	if sleepIsOff() then
		display alert "Не спать: сон не вернулся" message "Запрет сна всё ещё включён. Откройте программу и закройте её ещё раз." as critical
	else
		display notification "Mac засыпает как обычно." with title "Не спать — выключено"
	end if
	continue quit
end quit
