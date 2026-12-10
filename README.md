# ripper.ff

Lokaler Playlist-Downloader mit Retro-DAW-Oberfläche. Lädt alles, was yt-dlp kann (SoundCloud, YouTube, Bandcamp, Mixcloud …).

## Voraussetzungen
- Python 3.10+
- `yt-dlp` und `ffmpeg` im PATH (z. B. `brew install yt-dlp ffmpeg`)

## Starten
```bash
python3 server.py
```
Öffnet das Interface im Browser auf `http://127.0.0.1:8765/` (Port änderbar über `RIPPER_PORT`). Standard-Zielordner: `~/Music/SoundCloud`.

Alternativ per Doppelklick: `ripper.ff starten.command`.

## Mac-App
`mac/` enthält AppleScript, Startskripte und Icon für eine `ripper.ff.app` (Server im Hintergrund, Log unter `~/Library/Logs/ripper.ff.log`).

## Windows
[**ripper.ff.exe herunterladen**](https://github.com/fivesflip/ripper.ff/releases/download/windows/ripper.ff.exe) und doppelklicken. Python ist nicht nötig. Beim ersten Start lädt ripper.ff `yt-dlp` und `ffmpeg` (~130 MB) selbst nach `%LOCALAPPDATA%\ripper.ff\bin`. Das Fenster öffnet sich in Edge im App-Modus. Beenden über QUIT im Fenster. Log: `%LOCALAPPDATA%\ripper.ff\ripper.ff.log`.

Die .exe ist nicht signiert. Windows zeigt deshalb beim ersten Start „Der Computer wurde durch Windows geschützt“: auf **Weitere Informationen › Trotzdem ausführen** klicken.

Die .exe wird bei jedem Push von GitHub Actions gebaut (`.github/workflows/windows.yml`, Einstieg `windows/launcher.py`).

## Auto-Update
Die Mac-App und die Windows-.exe prüfen alle 6 Stunden, ob es auf `main` eine neue Version gibt, laden `server.py` und `index.html` und starten neu, sobald kein Download läuft. Abschalten mit `RIPPER_NO_UPDATE=1`. Kopien mit `.git`-Ordner aktualisieren sich nie selbst.
