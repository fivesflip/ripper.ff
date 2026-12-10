#!/bin/bash
# Öffnet das ripper.ff-Fenster (Chrome im App-Modus, sonst Standardbrowser).
URL="http://127.0.0.1:8765/"
if [ -d "/Applications/Google Chrome.app" ]; then
  open -na "Google Chrome" --args --app="$URL" --window-size=1320,940
else
  open "$URL"
fi
