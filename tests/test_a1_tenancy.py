"""A1 (list, detail, revoke parts). Bulk issue and export A1 checks land with steps 3-4."""
from tests.conftest import ALICE, BOB, find_cert


def test_missing_or_unknown_token_is_401(client):
    assert client.get("/api/certificates").status_code == 401
    assert client.get("/api/certificates", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_bob_list_contains_only_west(client, sql):
    r = client.get("/api/certificates", headers=BOB, params={"page_size": 100})
    assert r.status_code == 200
    body = r.json()
    west_serials = {s for (s,) in sql(
        "SELECT serial FROM certificates c JOIN tenants t ON t.id = c.tenant_id WHERE t.name='West'")}
    assert {c["serial"] for c in body["items"]} == west_serials
    assert body["total"] == len(west_serials)
    assert all(c["serial"].startswith("W-") for c in body["items"])


def test_bob_search_cannot_find_east_serial(client):
    east = find_cert(client, ALICE, "Casey Kim", "Safety 101")
    r = client.get("/api/certificates", headers=BOB, params={"q": east["serial"]})
    assert r.json() == {"items": [], "total": 0, "page": 1, "page_size": 20}


def test_cross_tenant_detail_is_indistinguishable_from_missing(client):
    east = find_cert(client, ALICE, "Casey Kim", "Safety 101")
    cross = client.get(f"/api/certificates/{east['id']}", headers=BOB)
    missing = client.get("/api/certificates/999999", headers=BOB)
    assert cross.status_code == missing.status_code == 404
    assert cross.json() == missing.json()


def test_cross_tenant_revoke_is_404_and_changes_nothing(client, sql):
    east = find_cert(client, ALICE, "Casey Kim", "Safety 101")
    before = sql("SELECT status, revoked_at FROM certificates WHERE id=?", (east["id"],))
    audits_before = sql("SELECT COUNT(*) FROM audit_events")[0][0]
    r = client.post(f"/api/certificates/{east['id']}/revoke", headers=BOB)
    assert r.status_code == 404
    assert r.json() == client.post("/api/certificates/999999/revoke", headers=BOB).json()
    assert sql("SELECT status, revoked_at FROM certificates WHERE id=?", (east["id"],)) == before
    assert sql("SELECT COUNT(*) FROM audit_events")[0][0] == audits_before


def test_courses_are_tenant_scoped(client, sql):
    east_ids = {i for (i,) in sql(
        "SELECT c.id FROM courses c JOIN tenants t ON t.id=c.tenant_id WHERE t.name='East'")}
    bob_ids = {c["id"] for c in client.get("/api/courses", headers=BOB).json()}
    assert bob_ids and not (bob_ids & east_ids)
