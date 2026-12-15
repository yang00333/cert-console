"""A7: revoke changes status once and writes exactly one REVOKE audit event."""
from concurrent.futures import ThreadPoolExecutor

import httpx

from tests.conftest import ALICE, find_cert


def revoke_count(sql, cert_id):
    return sql("SELECT COUNT(*) FROM audit_events WHERE certificate_id=? AND action='REVOKE'",
               (cert_id,))[0][0]


def test_revoke_then_repeat(client, sql):
    cert = find_cert(client, ALICE, "Alex Lee", "First Aid 201")
    assert cert["status"] == "ACTIVE"

    first = client.post(f"/api/certificates/{cert['id']}/revoke", headers=ALICE)
    assert first.status_code == 200
    assert first.json()["changed"] is True
    assert first.json()["status"] == "REVOKED"
    assert revoke_count(sql, cert["id"]) == 1
    revoked_at = first.json()["revoked_at"]

    repeat = client.post(f"/api/certificates/{cert['id']}/revoke", headers=ALICE)
    assert repeat.status_code == 200
    assert repeat.json()["changed"] is False
    assert repeat.json()["revoked_at"] == revoked_at
    assert revoke_count(sql, cert["id"]) == 1

    detail = client.get(f"/api/certificates/{cert['id']}", headers=ALICE).json()
    assert [e["action"] for e in detail["audit"]] == ["ISSUE", "REVOKE"]


def test_ten_concurrent_revokes_write_one_audit_event(server, client, sql):
    cert = find_cert(client, ALICE, "Riley Chen", "First Aid 201")
    assert cert["status"] == "ACTIVE"
    url = f"{server['base_url']}/api/certificates/{cert['id']}/revoke"

    def call(_):
        return httpx.post(url, headers=ALICE, timeout=60)

    with ThreadPoolExecutor(max_workers=10) as pool:
        responses = list(pool.map(call, range(10)))

    assert [r.status_code for r in responses] == [200] * 10
    assert sum(r.json()["changed"] for r in responses) == 1
    assert len({r.json()["revoked_at"] for r in responses}) == 1
    assert revoke_count(sql, cert["id"]) == 1
    assert sql("SELECT status FROM certificates WHERE id=?", (cert["id"],)) == [("REVOKED",)]
