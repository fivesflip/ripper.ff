#!/usr/bin/env python3
"""ripper.ff — lokaler Playlist-Downloader (SoundCloud, YouTube, Bandcamp, Mixcloud … – alles, was yt-dlp kann) mit Retro-DAW-Oberfläche.

Startet einen kleinen Webserver auf 127.0.0.1 und öffnet das Interface im Browser.
Benötigt yt-dlp und ffmpeg im PATH.
"""
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOST = "127.0.0.1"
PORT = int(os.environ.get("RIPPER_PORT", "8765"))
HERE = Path(__file__).resolve().parent
DEFAULT_OUT = str(Path.home() / "Music" / "SoundCloud")

WIN = os.name == "nt"
if WIN:
    DATA = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "ripper.ff"
    LOGFILE = DATA / "ripper.ff.log"
else:
    DATA = Path.home() / "Library" / "Application Support" / "ripper.ff"
    LOGFILE = Path.home() / "Library" / "Logs" / "ripper.ff.log"
BIN = DATA / "bin"                       # Windows: selbst geladenes yt-dlp/ffmpeg

# macOS-Apps (.command / Doppelklick) haben oft keinen Homebrew-PATH
os.environ["PATH"] = os.pathsep.join(
    [str(BIN), os.environ.get("PATH", ""), "/opt/homebrew/bin", "/usr/local/bin"]
)
# Windows: Kindprozesse ohne Konsolenfenster und mit UTF-8-Ausgabe
SP = {}
if WIN:
    os.environ["PYTHONUTF8"] = "1"
    os.environ["PYTHONIOENCODING"] = "utf-8"
    SP = {"encoding": "utf-8", "errors": "replace", "creationflags": subprocess.CREATE_NO_WINDOW}

YTDLP = shutil.which("yt-dlp")
FFMPEG = shutil.which("ffmpeg")
HINT_YT = "wird beim Start automatisch geladen" if WIN else "brew install yt-dlp"
HINT_FF = "wird beim Start automatisch geladen" if WIN else "brew install ffmpeg"


def reveal(path):
    """Ordner/Datei im Finder bzw. Explorer zeigen."""
    if WIN:
        if os.path.isfile(path):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        else:
            os.startfile(path)
    else:
        subprocess.Popen(["open", "-R", path] if os.path.isfile(path) else ["open", path])


def choose_folder():
    if WIN:
        ps = ("Add-Type -AssemblyName System.Windows.Forms;"
              "$f=New-Object System.Windows.Forms.Form -Property @{TopMost=$true};"
              "$d=New-Object System.Windows.Forms.FolderBrowserDialog;"
              "$d.Description='Zielordner für Downloads wählen';"
              "if($d.ShowDialog($f) -eq 'OK'){[Console]::Out.Write($d.SelectedPath)}")
        p = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", ps],
                           capture_output=True, text=True, **SP)
        return p.stdout.strip() or None
    script = 'POSIX path of (choose folder with prompt "Zielordner für Downloads wählen")'
    p = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    return p.stdout.strip().rstrip("/") if p.returncode == 0 else None


def kill_tree(p):
    try:
        if WIN:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, **SP)
        else:
            os.killpg(p.pid, signal.SIGTERM)
    except Exception:
        pass


def open_window(url):
    """Chrome/Edge im App-Modus (eigenes Fenster), sonst Standardbrowser."""
    if WIN:
        try:
            subprocess.Popen(["cmd", "/c", "start", "", "msedge", f"--app={url}", "--window-size=1320,940"], **SP)
            return
        except Exception:
            pass
    webbrowser.open(url)


def ensure_tools():
    """Windows: fehlendes yt-dlp/ffmpeg einmalig von GitHub nach BIN laden."""
    global YTDLP, FFMPEG
    if not WIN or (YTDLP and FFMPEG):
        return
    import zipfile
    BIN.mkdir(parents=True, exist_ok=True)
    try:
        if not YTDLP:
            log("SYS ⇩ lade yt-dlp …")
            _curl("https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe", out=BIN / "yt-dlp.exe")
            YTDLP = str(BIN / "yt-dlp.exe")
            log("SYS ✓ yt-dlp installiert", "ok")
        if not FFMPEG:
            log("SYS ⇩ lade ffmpeg (~130 MB, einmalig) …")
            z = BIN / "ffmpeg.zip"
            _curl("https://github.com/yt-dlp/FFmpeg-Builds/releases/download/latest/"
                  "ffmpeg-master-latest-win64-gpl.zip", out=z, timeout=1800)
            with zipfile.ZipFile(z) as zf:
                for m in zf.namelist():
                    name = m.rsplit("/", 1)[-1]
                    if name in ("ffmpeg.exe", "ffprobe.exe"):
                        (BIN / name).write_bytes(zf.read(m))
            z.unlink()
            FFMPEG = str(BIN / "ffmpeg.exe")
            log("SYS ✓ ffmpeg installiert", "ok")
        BUS.emit("tools")
    except Exception as e:
        log(f"SYS ✗ Tool-Download fehlgeschlagen: {e}", "err")


# --------------------------------------------------------------------------- events
class Bus:
    """Verteilt Events per Server-Sent-Events an alle offenen Browser-Tabs."""

    def __init__(self):
        self.clients: list[queue.Queue] = []
        self.lock = threading.Lock()

    def subscribe(self):
        q = queue.Queue()
        with self.lock:
            self.clients.append(q)
        return q

    def unsubscribe(self, q):
        with self.lock:
            if q in self.clients:
                self.clients.remove(q)

    def emit(self, kind, **data):
        data["type"] = kind
        with self.lock:
            for q in self.clients:
                q.put(data)


BUS = Bus()


def log(msg, level="info"):
    BUS.emit("log", msg=msg, level=level, t=time.strftime("%H:%M:%S"))


# --------------------------------------------------------------------------- helpers
def safe_name(s):
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", s or "").strip(" .")
    return s[:120] or "SoundCloud"


def slug_title(url):
    tail = url.rstrip("/").split("/")[-1].split("?")[0]
    if tail.isdigit():
        return f"Track #{tail}"
    return tail.replace("-", " ").title()


def fetch_info(url):
    cmd = [YTDLP, "--no-update", "--flat-playlist", "-J", url]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=180, **SP)
    if p.returncode != 0 or not p.stdout.strip():
        err = [l for l in p.stderr.splitlines() if "ERROR" in l]
        raise RuntimeError(err[-1] if err else (p.stderr.strip()[-300:] or "yt-dlp lieferte nichts"))
    d = json.loads(p.stdout)
    if d.get("_type") == "playlist":
        entries = []
        for i, e in enumerate(d.get("entries") or [], 1):
            if not e:
                continue
            u = e.get("url") or e.get("webpage_url")
            entries.append(
                {
                    "idx": i,
                    "title": e.get("title") or slug_title(u or str(e.get("id"))),
                    "uploader": e.get("uploader") or "",
                    "duration": e.get("duration"),
                    "url": u,
                    "id": str(e.get("id") or ""),
                }
            )
        return {
            "site": d.get("extractor_key") or "",
            "kind": "playlist",
            "title": d.get("title") or "Playlist",
            "uploader": d.get("uploader") or "",
            "entries": entries,
        }
    return {
        "site": d.get("extractor_key") or "",
        "kind": "track",
        "title": d.get("title") or "Track",
        "uploader": d.get("uploader") or "",
        "entries": [
            {
                "idx": 1,
                "title": d.get("title") or "Track",
                "uploader": d.get("uploader") or "",
                "duration": d.get("duration"),
                "url": d.get("webpage_url") or url,
            }
        ],
    }


ENRICH = {"proc": None, "gen": 0}


FREE_HOSTS = ("hypeddit", "toneden", "gate.fm", "fanlink", "dropbox", "wetransfer", "we.tl", "drive.google",
              "mega.nz", "mediafire", "bit.ly", "smarturl", "lnk.to", "linktr.ee", "ffm.to", "push.fm",
              "promo.", "free-dl", "freedl")
BUY_HOSTS = ("beatport", "bandcamp", "traxsource", "junodownload", "juno.co.uk", "music.apple", "itunes",
             "amazon.", "bleep.com", "7digital", "qobuz", "deejay.de", "decks.de", "hardwax", "discogs")


def classify_links(desc):
    """Zieht Links aus der Track-Beschreibung und sortiert sie in Free-Download / Kaufen / Sonstige."""
    out, seen = [], set()
    text = desc or ""
    for m in re.finditer(r"(https?://[^\s<>\"')\]]+|(?:www\.)?[a-z0-9-]+\.(?:com|to|fm|me|de|net|ly|io|ee)/[^\s<>\"')\]]+)", text, re.I):
        u = m.group(0).rstrip(".,;:!")
        if not u.lower().startswith("http"):
            u = "https://" + u
        low = u.lower()
        if low in seen or "soundcloud.com" in low or "instagram.com" in low or "facebook.com" in low \
                or "tiktok.com" in low or "twitter.com" in low or "x.com/" in low or "youtube.com" in low:
            continue
        seen.add(low)
        ctx = text[max(0, m.start() - 60):m.start()].lower()
        if any(h in low for h in BUY_HOSTS):
            kind = "buy"
        elif any(h in low for h in FREE_HOSTS) or "free" in ctx or "download" in ctx:
            kind = "free"
        else:
            kind = "link"
        host = re.sub(r"^https?://(www\.)?", "", u).split("/")[0]
        out.append({"kind": kind, "url": u, "host": host})
    order = {"free": 0, "buy": 1, "link": 2}
    out.sort(key=lambda x: order[x["kind"]])
    return out[:6]


def enrich(url, entries):
    """Lädt im Hintergrund Titel/Artist/Dauer/Links nach und erkennt DRM-Tracks (auch für DRM-Tracks)."""
    ENRICH["gen"] += 1
    gen = ENRICH["gen"]
    old = ENRICH["proc"]
    if old and old.poll() is None:
        old.kill()
    by_id = {e["id"]: e["idx"] for e in entries if e.get("id")}
    cmd = [YTDLP, "--no-update", "-i", "--skip-download", "--no-warnings",
           "--ignore-no-formats-error", "-j", url]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, **SP)
    ENRICH["proc"] = p
    BUS.emit("enrich", state="start", total=len(entries))
    n = 0
    for line in p.stdout:
        if ENRICH["gen"] != gen:
            break
        line = line.strip()
        if line.startswith("{"):
            try:
                d = json.loads(line)
            except ValueError:
                continue
            idx = by_id.get(str(d.get("id"))) or d.get("playlist_index")
            if not idx:
                continue
            n += 1
            drm = bool(d.get("_has_drm"))
            na = not drm and not d.get("formats")
            BUS.emit("meta", idx=idx, n=n, drm=drm, err="Nicht verfügbar (privat/gelöscht/gesperrt)" if na else None,
                     title=d.get("title") or "", uploader=d.get("uploader") or "",
                     artist=d.get("artist") or "", genre=d.get("genre") or "",
                     duration=d.get("duration"), page=d.get("webpage_url") or "",
                     links=classify_links(d.get("description")))
        elif "ERROR" in line:
            m = re.search(r"\] (\d+): (.*)", line)
            if m and m.group(1) in by_id:
                n += 1
                BUS.emit("meta", idx=by_id[m.group(1)], n=n, err=m.group(2),
                         drm="DRM" in m.group(2))
    p.wait()
    if ENRICH["gen"] == gen:
        BUS.emit("enrich", state="done")


# --------------------------------------------------------------------------- job
class Job:
    def __init__(self, entries, folder, fmt, quality, cover, workers, archive):
        self.id = uuid.uuid4().hex[:8]
        self.entries = entries
        self.folder = folder
        self.fmt = fmt
        self.quality = quality
        self.cover = cover
        self.workers = max(1, min(8, int(workers)))
        self.archive = archive
        self.cancelled = False
        self.procs: set[subprocess.Popen] = set()
        self.lock = threading.Lock()
        self.ok = self.fail = self.skip = 0

    def build_cmd(self, url):
        cmd = [YTDLP, "--no-update", "-x", "--newline", "--progress", "--no-overwrites",
               "--concurrent-fragments", "4"]
        if self.fmt != "orig":
            cmd += ["--audio-format", self.fmt]
            if self.fmt in ("mp3", "m4a", "opus", "vorbis"):
                cmd += ["--audio-quality", str(self.quality)]
        cmd += ["--embed-metadata", "--add-metadata"]
        if self.cover and self.fmt not in ("wav", "aiff"):
            cmd += ["--embed-thumbnail"]
        if self.archive:
            cmd += ["--download-archive", os.path.join(self.folder, ".sc-ripper-archive.txt")]
        cmd += [
            "--progress-template",
            "download:@@PROG %(progress._percent_str)s|%(progress._speed_str)s|%(progress._eta_str)s",
            "--print", "before_dl:@@TITLE %(title)s",
            "--print", "after_move:@@FILE %(filepath)s",
            "-o", os.path.join(self.folder, "%(title)s.%(ext)s"),
            url,
        ]
        return cmd

    def run_one(self, e):
        idx = e["idx"]
        if self.cancelled:
            return
        BUS.emit("track", idx=idx, state="start", pct=0)
        cmd = self.build_cmd(e["url"])
        p = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
            start_new_session=not WIN, **SP,
        )
        with self.lock:
            self.procs.add(p)
        got_file, errors, last_emit = None, [], 0.0
        try:
            for line in p.stdout:
                line = line.rstrip()
                if line.startswith("@@PROG "):
                    pct_s, speed, eta = (line[7:].split("|") + ["", ""])[:3]
                    try:
                        pct = float(pct_s.strip().rstrip("%"))
                    except ValueError:
                        continue
                    now = time.time()
                    if now - last_emit > 0.15 or pct >= 100:
                        last_emit = now
                        BUS.emit("track", idx=idx, state="dl", pct=pct,
                                 speed=speed.strip(), eta=eta.strip())
                        if pct >= 100:
                            BUS.emit("track", idx=idx, state="conv", pct=100)
                elif line.startswith("@@TITLE "):
                    BUS.emit("track", idx=idx, state="title", title=line[8:])
                elif line.startswith("@@FILE "):
                    got_file = line[7:]
                elif "has already been recorded in the archive" in line or "has already been downloaded" in line:
                    BUS.emit("track", idx=idx, state="skip")
                    log(f"CH{idx:02d} schon vorhanden – übersprungen")
                    with self.lock:
                        self.skip += 1
                    p.wait()
                    return
                elif "ERROR" in line:
                    errors.append(line)
                elif line.startswith("WARNING") and not any(x in line for x in ("older than 90 days", "update", "registered users", "--cookies")):
                    log(f"CH{idx:02d} {line}", "warn")
            p.wait()
        finally:
            with self.lock:
                self.procs.discard(p)
        if self.cancelled:
            BUS.emit("track", idx=idx, state="stop")
            return
        if p.returncode == 0 and not got_file:
            BUS.emit("track", idx=idx, state="skip")
            log(f"CH{idx:02d} schon vorhanden – übersprungen")
            with self.lock:
                self.skip += 1
        elif p.returncode == 0:
            BUS.emit("track", idx=idx, state="done", pct=100, file=got_file or "")
            log(f"CH{idx:02d} ✓ {os.path.basename(got_file) if got_file else e['title']}", "ok")
            with self.lock:
                self.ok += 1
        else:
            msg = errors[-1] if errors else f"yt-dlp exit {p.returncode}"
            if "DRM" in msg:
                msg = "DRM-geschützt (Label-Release) – nicht ladbar"
            elif "404" in msg:
                msg = "Nicht gefunden / privat"
            else:
                msg = re.sub(r"^ERROR: (\[[^\]]+\] )?(\S+: )?", "", msg)
            BUS.emit("track", idx=idx, state="error", msg=msg)
            log(f"CH{idx:02d} ✗ {msg}", "err")
            with self.lock:
                self.fail += 1

    def run(self):
        os.makedirs(self.folder, exist_ok=True)
        BUS.emit("job", state="start", id=self.id, total=len(self.entries), folder=self.folder)
        log(f"REC ▶ {len(self.entries)} Spuren → {self.folder}  [{self.fmt.upper()}, {self.workers}x parallel]")
        with ThreadPoolExecutor(max_workers=self.workers) as ex:
            list(ex.map(self.run_one, self.entries))
        try:
            if not any(n for n in os.listdir(self.folder) if not n.startswith(".")) and not self.ok:
                for n in os.listdir(self.folder):
                    os.remove(os.path.join(self.folder, n))
                os.rmdir(self.folder)
        except OSError:
            pass
        state = "stopped" if self.cancelled else "done"
        BUS.emit("job", state=state, id=self.id, ok=self.ok, fail=self.fail, skip=self.skip,
                 folder=self.folder)
        log(f"■ {'Abgebrochen' if self.cancelled else 'Fertig'} – {self.ok} ok, {self.skip} übersprungen, {self.fail} Fehler",
            "ok" if not self.fail else "warn")
        global CURRENT
        CURRENT = None

    def cancel(self):
        self.cancelled = True
        with self.lock:
            for p in list(self.procs):
                kill_tree(p)


CURRENT: Job | None = None


# --------------------------------------------------------------------------- http
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def _local_only(self):
        # Schutz gegen Fremd-Webseiten, die an localhost posten
        origin = self.headers.get("Origin")
        if origin and origin not in (f"http://{HOST}:{PORT}", f"http://localhost:{PORT}"):
            self._json({"error": "forbidden"}, 403)
            return False
        return True

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            b = (HERE / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        elif self.path == "/api/status":
            ver = ""
            if YTDLP:
                try:
                    ver = subprocess.run([YTDLP, "--version"], capture_output=True, text=True,
                                         timeout=20, **SP).stdout.strip()
                except Exception:
                    pass
            self._json({"ytdlp": bool(YTDLP), "ytdlp_version": ver, "ffmpeg": bool(FFMPEG),
                        "default_out": DEFAULT_OUT, "busy": CURRENT is not None,
                        "hint_yt": HINT_YT, "hint_ff": HINT_FF})
        elif self.path == "/api/events":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            q = BUS.subscribe()
            try:
                self.wfile.write(b": hi\n\n")
                self.wfile.flush()
                while True:
                    try:
                        ev = q.get(timeout=15)
                        self.wfile.write(f"data: {json.dumps(ev)}\n\n".encode())
                    except queue.Empty:
                        self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                BUS.unsubscribe(q)
        else:
            self.send_error(404)

    def do_POST(self):
        global CURRENT
        if not self._local_only():
            return
        try:
            body = self._body()
        except Exception:
            return self._json({"error": "bad json"}, 400)

        if self.path == "/api/info":
            url = (body.get("url") or "").strip()
            if not re.match(r"^https?://[^\s/]+\.[^\s/]+", url):
                return self._json({"error": "Das sieht nicht nach einem Link aus (muss mit http:// oder https:// beginnen)."}, 400)
            log(f"LOAD {url}")
            try:
                info = fetch_info(url)
            except Exception as ex:
                log(f"LOAD fehlgeschlagen: {ex}", "err")
                return self._json({"error": str(ex)}, 500)
            log(f"LOAD ✓ „{info['title']}“ – {len(info['entries'])} Spuren", "ok")
            if info["kind"] == "playlist" and info["entries"]:
                threading.Thread(target=enrich, args=(url, info["entries"]), daemon=True).start()
            return self._json(info)

        if self.path == "/api/download":
            if CURRENT:
                return self._json({"error": "Es läuft bereits ein Download."}, 409)
            entries = body.get("entries") or []
            if not entries:
                return self._json({"error": "Keine Spuren ausgewählt."}, 400)
            out = os.path.expanduser(body.get("outdir") or DEFAULT_OUT)
            folder = os.path.join(out, safe_name(body.get("folder") or "SoundCloud"))
            fmt = body.get("format", "mp3")
            if fmt not in ("mp3", "m4a", "flac", "wav", "opus", "orig"):
                fmt = "mp3"
            CURRENT = Job(entries, folder, fmt, str(body.get("quality", "0"))[:5],
                          bool(body.get("cover", True)), body.get("workers", 4),
                          bool(body.get("archive", True)))
            threading.Thread(target=CURRENT.run, daemon=True).start()
            return self._json({"ok": True, "id": CURRENT.id, "folder": folder})

        if self.path == "/api/cancel":
            if CURRENT:
                CURRENT.cancel()
                log("STOP ■ Abbruch angefordert", "warn")
            return self._json({"ok": True})

        if self.path == "/api/reveal":
            path = os.path.expanduser(body.get("path") or DEFAULT_OUT)
            os.makedirs(path, exist_ok=True) if not os.path.exists(path) else None
            reveal(path)
            return self._json({"ok": True})

        if self.path == "/api/export":
            rows = body.get("rows") or []
            if not rows:
                return self._json({"error": "Nichts zu exportieren."}, 400)
            out = os.path.expanduser(body.get("outdir") or DEFAULT_OUT)
            folder = os.path.join(out, safe_name(body.get("folder") or "SoundCloud"))
            os.makedirs(folder, exist_ok=True)
            name = safe_name(body.get("name") or "DRM-Tracks") + ".csv"
            path = os.path.join(folder, name)
            cols = ["Nr", "Titel", "Artist", "Genre", "Dauer", "Quelle", "Free-Download",
                    "Kauf-Link", "Weitere Links", "Beatport-Suche", "Bandcamp-Suche", "Traxsource-Suche"]

            def cell(v):
                v = str(v if v is not None else "")
                return '"' + v.replace('"', '""') + '"' if any(c in v for c in ';"\n') else v

            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                f.write(";".join(cols) + "\r\n")
                for r in rows:
                    f.write(";".join(cell(r.get(c, "")) for c in cols) + "\r\n")
            log(f"EXPORT ✓ {len(rows)} Spuren → {path}", "ok")
            reveal(path)
            return self._json({"ok": True, "path": path})

        if self.path == "/api/quit":
            if CURRENT:
                CURRENT.cancel()
            if ENRICH["proc"] and ENRICH["proc"].poll() is None:
                kill_tree(ENRICH["proc"])
            log("SYS ⏻ ripper.ff wird beendet", "warn")
            self._json({"ok": True})
            threading.Timer(0.3, lambda: os._exit(0)).start()
            return

        if self.path == "/api/choose-folder":
            path = choose_folder()
            return self._json({"path": path} if path else {"cancelled": True})

        if self.path == "/api/update-ytdlp":
            log("SYS yt-dlp Update läuft …")
            if "/opt/homebrew/" in (YTDLP or "") or "/usr/local/Cellar" in os.path.realpath(YTDLP or ""):
                cmd = ["brew", "upgrade", "yt-dlp"]
            elif not getattr(sys, "frozen", False) and Path(YTDLP or "").parent == Path(sys.executable).parent:
                cmd = [sys.executable, "-m", "pip", "install", "-U", "yt-dlp"]
            else:
                cmd = [YTDLP, "-U"]                  # Standalone-Binary (z. B. Windows)
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=600, **SP)
            tail = (p.stdout + p.stderr).strip().splitlines()[-1:] or [""]
            log(f"SYS Update {'✓' if p.returncode == 0 else '✗'} {tail[0]}",
                "ok" if p.returncode == 0 else "err")
            return self._json({"ok": p.returncode == 0})

        self.send_error(404)


# --------------------------------------------------------------------------- auto-update
# Holt neue Versionen von GitHub nach <DATA>/app (start.sh bzw. die Windows-.exe
# starten bevorzugt diese Kopie) und startet neu, sobald nichts läuft.
REPO = "fivesflip/ripper.ff"
UPD_DIR = DATA / "app"
UPD_FILES = ("server.py", "index.html")
UPD_EVERY = 6 * 3600


def _curl(url, out=None, accept=None, timeout=60):
    cmd = ["curl", "-fsSL", "--max-time", str(timeout), url]
    if accept:
        cmd[1:1] = ["-H", f"Accept: {accept}"]
    if out:
        cmd += ["-o", str(out)]
    return subprocess.run(cmd, capture_output=True, text=out is None, check=True,
                          **(SP if out is None else {k: v for k, v in SP.items() if k == "creationflags"})).stdout


def installed_commit():
    f = HERE / ".commit"
    return f.read_text().strip() if f.exists() else ""


def fetch_update():
    """Lädt die neueste Version, falls nötig. True = neue Version liegt bereit."""
    import tarfile
    import tempfile
    sha = _curl(f"https://api.github.com/repos/{REPO}/commits/main",
                accept="application/vnd.github.sha").strip()
    if not re.fullmatch(r"[0-9a-f]{40}", sha) or sha == installed_commit():
        return False
    with tempfile.TemporaryDirectory() as tmp:
        tgz = Path(tmp) / "src.tgz"
        _curl(f"https://codeload.github.com/{REPO}/tar.gz/{sha}", out=tgz)
        with tarfile.open(tgz) as tf:
            got = {}
            for m in tf.getmembers():
                name = m.name.split("/", 1)[-1]
                if m.isfile() and name in UPD_FILES:
                    got[name] = tf.extractfile(m).read()
        if set(got) != set(UPD_FILES):
            raise RuntimeError("Update unvollständig")
        compile(got["server.py"], "server.py", "exec")      # kaputten Code nie installieren
        UPD_DIR.mkdir(parents=True, exist_ok=True)
        for name, data in got.items():
            part = UPD_DIR / (name + ".part")
            part.write_bytes(data)
            os.replace(part, UPD_DIR / name)
        (UPD_DIR / ".commit").write_text(sha + "\n")
    log(f"SYS ⇪ Update {sha[:7]} geladen – Neustart, sobald nichts läuft", "ok")
    return True


def updater():
    if os.environ.get("RIPPER_NO_UPDATE") or (HERE / ".git").exists():
        return                                    # Entwicklerkopie: nie überschreiben
    time.sleep(5)
    while True:
        try:
            ready = fetch_update()
        except Exception as e:
            print(f"Update-Check fehlgeschlagen: {e}")
            ready = False
        if ready:
            while CURRENT is not None or (ENRICH["proc"] and ENRICH["proc"].poll() is None):
                time.sleep(10)
            BUS.emit("reload")
            time.sleep(0.5)
            print("Neustart mit neuer Version")
            args = [a for a in sys.argv[1:] if a != "--daemon"]
            if "--no-browser" not in args:
                args.append("--no-browser")
            if getattr(sys, "frozen", False):          # Windows-.exe lädt UPD_DIR/server.py selbst
                cmd = [sys.executable, *args]
            else:
                cmd = [sys.executable, str(UPD_DIR / "server.py"), *args]
            if WIN:
                SRV["srv"].server_close()               # Port freigeben, dann neu starten
                subprocess.Popen(cmd, creationflags=subprocess.DETACHED_PROCESS, close_fds=True)
                os._exit(0)
            os.execv(cmd[0], cmd)
        time.sleep(UPD_EVERY)


SRV = {}


def daemonize_win(logfile):
    """Windows/pythonw: kein Fork, nur Ausgabe ins Log umleiten."""
    Path(logfile).parent.mkdir(parents=True, exist_ok=True)
    f = open(logfile, "a", buffering=1, encoding="utf-8")
    sys.stdout = sys.stderr = f


def daemonize(logfile):
    """Vom Starter lösen (double fork), damit der Server weiterläuft, wenn die .app-Hülle endet."""
    if os.fork() > 0:
        os._exit(0)
    os.setsid()
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    if os.fork() > 0:
        os._exit(0)
    os.chdir("/")
    fd = os.open(logfile, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    nul = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nul, 0)
    os.dup2(fd, 1)
    os.dup2(fd, 2)
    sys.stdout = os.fdopen(1, "w", buffering=1)
    sys.stderr = os.fdopen(2, "w", buffering=1)


def main():
    if WIN and ("--daemon" in sys.argv or sys.stdout is None):
        daemonize_win(LOGFILE)
    elif "--daemon" in sys.argv:
        daemonize(str(LOGFILE))
    if not YTDLP:
        print(f"yt-dlp nicht gefunden ({HINT_YT})")
    if not FFMPEG:
        print(f"ffmpeg nicht gefunden ({HINT_FF})")
    try:
        srv = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError:
        # läuft schon – nur das Fenster öffnen
        print(f"ripper.ff läuft bereits auf http://{HOST}:{PORT}/")
        if "--no-browser" not in sys.argv:
            open_window(f"http://{HOST}:{PORT}/")
        return
    srv.daemon_threads = True
    SRV["srv"] = srv
    threading.Thread(target=updater, daemon=True).start()
    threading.Thread(target=ensure_tools, daemon=True).start()
    url = f"http://{HOST}:{PORT}/"
    print(f"ripper.ff läuft auf {url}  (Ctrl+C zum Beenden)")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.6, lambda: open_window(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        if CURRENT:
            CURRENT.cancel()
        print("\nTschüss.")


if __name__ == "__main__":
    main()
