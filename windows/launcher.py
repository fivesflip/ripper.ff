"""Einstieg der Windows-.exe: startet die per Auto-Update geladene server.py,
sonst die mitgelieferte."""
import os
import runpy
import sys
from pathlib import Path

if False:  # nur für PyInstaller: zieht alle Module, die server.py braucht, mit in die .exe
    import server  # noqa: F401

base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "ripper.ff" / "app"
bundled = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
target = base / "server.py" if (base / "server.py").exists() else bundled / "server.py"
sys.argv[0] = str(target)
runpy.run_path(str(target), run_name="__main__")
