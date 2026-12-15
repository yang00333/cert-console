"""One-command startup: python3 start.py [--reset] [--port 8000]

Creates .venv if missing, installs requirements.txt when it changed, then starts uvicorn.
The app initialises (and seeds) the database on startup if the DB file does not exist.
"""
import argparse
import hashlib
import os
import socket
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


def port_in_use(host: str, port: int) -> bool:
    """Same bind uvicorn will attempt (SO_REUSEADDR, like uvicorn), so TIME_WAIT is not a
    false positive but a live listener is."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
        except OSError:
            return True
    return False


def listener_pids(port: int) -> str:
    """Best effort: PIDs listening on the port, via lsof if available."""
    try:
        out = subprocess.run(
            ["lsof", "-t", f"-iTCP:{port}", "-sTCP:LISTEN"],
            capture_output=True, text=True, timeout=5,
        ).stdout.split()
    except (OSError, subprocess.SubprocessError):
        return ""
    return ", ".join(out)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="delete and re-seed the demo DB")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    # Before installing, resetting or seeding anything: fail fast on a busy port.
    if port_in_use(args.host, args.port):
        pids = listener_pids(args.port)
        who = f" by PID {pids}" if pids else ""
        print(
            f"Port {args.port} on {args.host} is already in use{who}.\n"
            f"Stop that process or pass --port <other>. Nothing was reset or started.",
            file=sys.stderr,
        )
        sys.exit(1)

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
