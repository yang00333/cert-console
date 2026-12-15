"""One-command startup: python3 start.py [--reset] [--port 8000]

Creates .venv if missing, installs requirements.txt when it changed, then starts uvicorn.
The app initialises (and seeds) the database on startup if the DB file does not exist.
"""
import argparse
import hashlib
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
VENV_PY = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
REQS = ROOT / "requirements.txt"
STAMP = VENV / ".requirements.sha256"
DEFAULT_DB = ROOT / "data" / "app.db"


def ensure_venv() -> None:
    if not VENV_PY.exists():
        print("Creating .venv ...", flush=True)
        subprocess.check_call([sys.executable, "-m", "venv", str(VENV)])
    digest = hashlib.sha256(REQS.read_bytes()).hexdigest()
    if not STAMP.exists() or STAMP.read_text().strip() != digest:
        print("Installing requirements ...", flush=True)
        subprocess.check_call([str(VENV_PY), "-m", "pip", "install", "-q", "-r", str(REQS)])
        STAMP.write_text(digest)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="delete and re-seed the demo DB")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    in_venv = Path(sys.prefix).resolve() == VENV.resolve()
    if not in_venv:
        ensure_venv()
        os.execv(str(VENV_PY), [str(VENV_PY), str(ROOT / "start.py"), *sys.argv[1:]])

    db_path = Path(os.environ.setdefault("CERT_DB", str(DEFAULT_DB)))
    if args.reset:
        for suffix in ("", "-wal", "-shm"):
            Path(str(db_path) + suffix).unlink(missing_ok=True)
        print(f"Reset {db_path}", flush=True)

    import uvicorn

    os.chdir(ROOT)
    print(f"Serving on http://{args.host}:{args.port}  (DB: {db_path})", flush=True)
    uvicorn.run("app.main:app", host=args.host, port=args.port, workers=1)


if __name__ == "__main__":
    main()
