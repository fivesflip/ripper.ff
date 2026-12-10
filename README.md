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
