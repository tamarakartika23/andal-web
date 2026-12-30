"""Menyiapkan dan menjalankan ANDAL Web: python run.py [--port 8000] [--no-browser]"""
import argparse
import hashlib
import os
import subprocess
import sys
import threading
import time
import urllib.request
import venv
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def prepare():
    """Buat .venv dan pasang paket; diulang hanya bila requirements.txt berubah."""
    stamp, need = VENV / "terpasang.txt", hashlib.sha256((ROOT / "requirements.txt").read_bytes()).hexdigest()
    if PYTHON.exists() and stamp.exists() and stamp.read_text() == need:
        return
    print("Menyiapkan paket Python (hanya sekali, perlu internet)...")
    if not PYTHON.exists():
        venv.create(VENV, with_pip=True)
    subprocess.run([str(PYTHON), "-m", "pip", "install", "-q", "-r", str(ROOT / "requirements.txt")], check=True)
    stamp.write_text(need)


def open_when_ready(url):
    for _ in range(60):
        time.sleep(0.5)
        try:
            urllib.request.urlopen(url + "/api/status", timeout=2).close()
        except OSError:
            continue
        webbrowser.open(url)
        return


def main():
    if sys.version_info < (3, 10):
        sys.exit("ANDAL Web memerlukan Python 3.10 atau lebih baru.")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--no-browser", action="store_true")
    a = p.parse_args()
    prepare()
    url = f"http://127.0.0.1:{a.port}"
    print(f"ANDAL Web: {url}  (Ctrl+C untuk berhenti)")
    if not a.no_browser:
        threading.Thread(target=open_when_ready, args=(url,), daemon=True).start()
    try:
        # 127.0.0.1: hanya komputer ini yang dapat membukanya
        code = subprocess.call([str(PYTHON), "-m", "uvicorn", "backend.app:app", "--host", "127.0.0.1",
                                "--port", str(a.port), "--log-level", "warning"], cwd=ROOT)
    except KeyboardInterrupt:
        code = 0
    sys.exit(code)


if __name__ == "__main__":
    main()
