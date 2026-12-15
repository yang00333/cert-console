"""Real-server fixture (AGENTS.md rule 10): every test talks HTTP to a uvicorn subprocess
running on a temp DB and a free port. Never use FastAPI's TestClient here."""
import os
import socket
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def server(tmp_path_factory):
    yield from run_server(tmp_path_factory.mktemp("db") / "test.db")


def run_server(db_file: Path, extra_env: dict | None = None):
    """Generator: start uvicorn on db_file, yield {base_url, db}, then stop it. Test modules
    that mutate shared seed data override `server` with a module-scoped fresh one."""
    port = _free_port()
    env = {**os.environ, "CERT_DB": str(db_file), **(extra_env or {})}
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
         "--port", str(port), "--log-level", "warning"],
        cwd=ROOT, env=env,
    )
    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 15
    while True:
        if proc.poll() is not None:
            raise RuntimeError(f"server exited early with code {proc.returncode}")
        try:
            if httpx.get(f"{base_url}/api/health", timeout=1).status_code == 200:
                break
        except httpx.TransportError:
            pass
        if time.monotonic() > deadline:
            proc.kill()
            raise RuntimeError("server did not become healthy within 15s")
        time.sleep(0.1)
    yield {"base_url": base_url, "db": db_file}
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


@pytest.fixture
def client(server):
    with httpx.Client(base_url=server["base_url"], timeout=60) as c:
        yield c


ALICE = {"Authorization": "Bearer alice-token"}
BOB = {"Authorization": "Bearer bob-token"}


@pytest.fixture
def sql(server):
    """Read-only SQL against the server's DB file, to check side effects directly."""
    def run(query: str, params=()):
        conn = sqlite3.connect(f"file:{server['db']}?mode=ro", uri=True)
        try:
            return conn.execute(query, params).fetchall()
        finally:
            conn.close()
    return run


def find_cert(client, headers, learner: str, course: str) -> dict:
    r = client.get("/api/certificates", headers=headers, params={"q": learner, "page_size": 100})
    assert r.status_code == 200, r.text
    matches = [c for c in r.json()["items"] if c["course_title"] == course]
    assert len(matches) == 1, matches
    return matches[0]
