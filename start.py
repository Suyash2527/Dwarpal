"""Start Dwarpal with one command: python start.py

The first run makes a private Python environment in .venv and installs the
pinned packages from requirements.txt there. Nothing is installed system-wide.
"""

import hashlib
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
PY = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
LOCK = ROOT / "requirements.txt"
STAMP = VENV / ".dwarpal"


def main() -> int:
    if sys.version_info < (3, 11):
        print(f"Dwarpal needs Python 3.11 or newer. This is {sys.version.split()[0]}.\nGet a newer one from https://www.python.org/downloads/ and run this again.")
        return 1
    want = hashlib.sha256(LOCK.read_bytes() + sys.version.encode()).hexdigest()
    if not PY.exists() or not STAMP.exists() or STAMP.read_text() != want:
        print("Setting up. This happens once and takes a minute or two.")
        try:
            subprocess.run([sys.executable, "-m", "venv", "--clear", str(VENV)], check=True)
            subprocess.run([str(PY), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r", str(LOCK)], check=True)
        except subprocess.CalledProcessError:
            print("\nThe setup did not finish. Check the internet connection and the message above, then run this again.")
            if sys.platform.startswith("linux"):
                print("On Ubuntu or Debian, this may be needed first: sudo apt install python3-venv")
            return 1
        STAMP.write_text(want)
    args = sys.argv[1:] or ["serve", "--open"]
    try:
        return subprocess.run([str(PY), "-m", "dwarpal", *args], cwd=ROOT, env={**os.environ, "PYTHONUTF8": "1"}).returncode
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
