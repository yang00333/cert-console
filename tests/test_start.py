"""start.py must refuse a busy port before resetting or seeding the DB."""
import os
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_busy_port_exits_before_reset(tmp_path):
    db_file = tmp_path / "keep.db"
    db_file.write_bytes(b"sentinel")

    with socket.socket() as blocker:
        blocker.bind(("127.0.0.1", 0))
        blocker.listen()
        port = blocker.getsockname()[1]
        result = subprocess.run(
            [sys.executable, str(ROOT / "start.py"), "--reset", "--port", str(port)],
            env={**os.environ, "CERT_DB": str(db_file)},
            capture_output=True, text=True, timeout=30,
        )

    assert result.returncode == 1
    assert f"Port {port} on 127.0.0.1 is already in use by PID {os.getpid()}" in result.stderr
    assert "Nothing was reset" in result.stderr
    assert db_file.read_bytes() == b"sentinel"  # --reset did not run
