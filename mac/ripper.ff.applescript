-- ripper.ff – Mac-App-Hülle. Bleibt offen, solange der Server läuft.
property baseURL : "http://127.0.0.1:8765/"
property startedAt : missing value

on res()
	return POSIX path of (path to me) & "Contents/Resources/"
end res

on run
	set startedAt to current date
	try
		do shell script quoted form of (my res() & "start.sh")
	on error errMsg
		display alert "ripper.ff" message errMsg
		quit
		return
	end try
	do shell script quoted form of (my res() & "open-window.sh")
end run

on reopen
	do shell script quoted form of (my res() & "open-window.sh")
end reopen

on idle
	try
		do shell script "curl -s -o /dev/null --max-time 2 " & baseURL
	on error
		-- Server weg (z. B. QUIT im Fenster) → App beenden
		if startedAt is not missing value and ((current date) - startedAt) > 15 then quit
	end try
	return 5
end idle

on quit
	try
		do shell script "curl -s -X POST -H 'Content-Type: application/json' -d '{}' --max-time 2 " & baseURL & "api/quit"
	end try
	continue quit
end quit
