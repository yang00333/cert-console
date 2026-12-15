"""A6 export growth + A1 export isolation, on a module-scoped server whose DB holds the seed
plus 100,000 generated East certificates (scripts/gen_certs.py).

Note: comparing two exports alone cannot catch a missing id tiebreaker, because SQLite returns
ties in index/id order by accident. The explicit tiebreaker check is
tests/test_a5_local_dates.py::test_every_order_by_ends_with_id_tiebreaker; here we check the
exact expected order (tiebreaker included) and repeat-stability.
"""
import csv
import io
import subprocess
import sys
import time

import httpx
import pytest

from tests.conftest import ALICE, BOB, ROOT, run_server

SEARCH = "Learner 1"  # matches "Gen Learner 100".."199": about half the generated rows
SQL_COL = {"learner_name": "learner_name", "issue_date": "local_date",
           "course_title": "course_title", "serial": "serial"}


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    db_file = tmp_path_factory.mktemp("a6") / "a6.db"
    subprocess.run([sys.executable, str(ROOT / "scripts/gen_certs.py"), "--tenant", "East",
                    "--count", "100000", "--db", str(db_file)], check=True, cwd=ROOT)
    yield from run_server(db_file)


def export(client, headers, **params) -> tuple[list[list[str]], float]:
    t0 = time.monotonic()
    r = client.get("/api/certificates/export.csv", headers=headers, params=params)
    elapsed = time.monotonic() - t0
    assert r.status_code == 200, r.text
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[0] == ["learner_name", "course_title", "serial_number", "issue_date"]
    return rows[1:], elapsed


def expected_serials(sql, sort, order, q):
    d = order.upper()
    return [s for (s,) in sql(
        "SELECT c.serial FROM certificates c JOIN tenants t ON t.id = c.tenant_id"
        " WHERE t.name = 'East' AND (c.learner_name LIKE ? OR c.serial LIKE ?)"
        f" ORDER BY c.{SQL_COL[sort]} {d}, c.id {d}", (f"%{q}%", f"%{q}%"))]


@pytest.mark.parametrize("sort,order", [
    ("learner_name", "desc"),   # ~500-row ties
    ("issue_date", "desc"),     # ~1,100-row ties on the local date
    ("course_title", "desc"),   # ~10,000-row ties
    ("serial", "asc"),
])
def test_a6_export_exact_rows_order_and_stable(client, sql, sort, order):
    first, t1 = export(client, ALICE, q=SEARCH, sort=sort, order=order)
    second, t2 = export(client, ALICE, q=SEARCH, sort=sort, order=order)
    assert t1 < 60 and t2 < 60, (t1, t2)

    expected = expected_serials(sql, sort, order, SEARCH)
    assert len(expected) > 40_000
    assert [r[2] for r in first] == expected      # exactly the matching East rows, in order
    assert first == second                        # identical repeat, ties included
    assert all(SEARCH in r[0] or SEARCH in r[2] for r in first)


def test_a6_list_succeeds_while_export_streams(server, client):
    url = f"{server['base_url']}/api/certificates/export.csv"
    with httpx.Client(timeout=60) as exporter:
        with exporter.stream("GET", url, headers=ALICE,
                             params={"sort": "issue_date", "order": "desc"}) as resp:
            assert resp.status_code == 200
            chunks = resp.iter_text()
            received = next(chunks)                # export is now in flight

            t0 = time.monotonic()
            listed = client.get("/api/certificates", headers=ALICE, params={"q": SEARCH})
            assert listed.status_code == 200
            assert listed.json()["total"] > 40_000
            assert time.monotonic() - t0 < 5

            received += "".join(chunks)
    assert len(received.strip().splitlines()) == 1 + 100_003  # header + seed 3 + generated


def test_a1_bob_export_has_only_west_rows(client, sql):
    rows, _ = export(client, BOB, sort="serial", order="asc")
    west = sorted(s for (s,) in sql(
        "SELECT serial FROM certificates c JOIN tenants t ON t.id=c.tenant_id WHERE t.name='West'"))
    assert [r[2] for r in rows] == west


def test_export_rejects_unknown_sort(client):
    r = client.get("/api/certificates/export.csv", headers=ALICE, params={"sort": "nope"})
    assert r.status_code == 400
