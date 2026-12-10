#!/bin/bash
# Startet den ripper.ff-Server im Hintergrund (falls nicht schon aktiv) und wartet, bis er antwortet.
export PATH="/Library/Frameworks/Python.framework/Versions/Current/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
RES="$(cd "$(dirname "$0")" && pwd)"
URL="http://127.0.0.1:8765/"
LOG="$HOME/Library/Logs/ripper.ff.log"
up() { curl -s -o /dev/null --max-time 1 "$URL"; }
up && exit 0
PY=""
for c in python3.14 python3.13 python3.12 python3.11 python3.10 python3; do
  p="$(command -v "$c")" || continue
  "$p" -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' 2>/dev/null && { PY="$p"; break; }
done
[ -z "$PY" ] && { echo "Python 3.10 oder neuer fehlt (brew install python)"; exit 2; }
SRV="$RES/server.py"
UPD="$HOME/Library/Application Support/ripper.ff/app/server.py"   # vom Auto-Update geladen
[ -f "$UPD" ] && SRV="$UPD"
nohup "$PY" -u "$SRV" --no-browser >>"$LOG" 2>&1 </dev/null &
for i in $(seq 1 100); do up && exit 0; sleep 0.1; done
echo "Server startet nicht – siehe $LOG"; exit 3
