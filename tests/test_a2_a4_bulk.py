"""A1 (bulk part), A2 retry safety, A3 key misuse, A4 learner outcomes.

Runs on its own server + DB (module-scoped `server` override) because bulk issue mutates
the seed data other modules rely on.
"""
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from tests.conftest import ALICE, BOB, run_server


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    # 150 ms inside the transaction after the key lookup: concurrent callers overlap in
    # SQLite every time, so plain BEGIN fails this module (see app/bulk.py _TEST_DELAY_S).
    yield from run_server(tmp_path_factory.mktemp("bulk") / "bulk.db",
                          {"CERT_TEST_BULK_DELAY_MS": "150"})


def course_id(client, headers, title):
    courses = client.get("/api/courses", headers=headers).json()
    return next(c["id"] for c in courses if c["title"] == title)


def counts(sql):
    return {t: sql(f"SELECT COUNT(*) FROM {t}")[0][0]
            for t in ("certificates", "audit_events", "bulk_operations")}


def bulk(client, headers, key, body):
    return client.post("/api/bulk-issue", headers={**headers, "Idempotency-Key": key}, json=body)


# ---------------------------------------------------------------- A4

def test_a4_outcomes_completed_incomplete_already_certified(client, sql):
    """West Safety 101: Alex Lee + Sam Park completed, Jordan Wu incomplete, Casey Kim certified."""
    cid = course_id(client, BOB, "Safety 101")
    r = bulk(client, BOB, "a4-west-safety", {"course_id": cid})
    assert r.status_code == 200, r.text
    body = r.json()
    by_name = {o["learner_name"]: o for o in body["outcomes"]}
    assert by_name["Alex Lee"]["outcome"] == "issued"
    assert by_name["Sam Park"]["outcome"] == "issued"
    assert (by_name["Jordan Wu"]["outcome"], by_name["Jordan Wu"]["reason"]) == ("skipped", "incomplete")
    assert (by_name["Casey Kim"]["outcome"], by_name["Casey Kim"]["reason"]) == ("skipped", "already_certified")
    assert body["summary"] == {"issued": 2, "skipped": 2, "failed": 0}

    # Every issued certificate exists in West with exactly one ISSUE audit event tied to the op.
    for name in ("Alex Lee", "Sam Park"):
        cert_id = by_name[name]["certificate_id"]
        assert sql("SELECT action, operation_id FROM audit_events WHERE certificate_id=?",
                   (cert_id,)) == [("ISSUE", body["operation_id"])]
    # The new certificates appear in Bob's list with the West-local date.
    listed = client.get("/api/certificates", headers=BOB, params={"q": "Sam Park"}).json()
    assert listed["total"] == 1 and listed["items"][0]["course_title"] == "Safety 101"

    # A new key on the same course issues nothing more: duplicates are skipped with reasons.
    again = bulk(client, BOB, "a4-west-safety-2", {"course_id": cid}).json()
    assert again["summary"] == {"issued": 0, "skipped": 4, "failed": 0}
    assert {o["reason"] for o in again["outcomes"]} == {"incomplete", "already_certified"}


# ---------------------------------------------------------------- A2

def test_a2_concurrent_same_key_runs_once(server, client, sql):
    """20 callers with one key, released together. Exactly one executes; all get its result."""
    cid = course_id(client, ALICE, "Safety 101")
    before = counts(sql)
    barrier = threading.Barrier(20)
    url = f"{server['base_url']}/api/bulk-issue"

    def call(_):
        barrier.wait()
        return httpx.post(url, headers={**ALICE, "Idempotency-Key": "a2-concurrent"},
                          json={"course_id": cid}, timeout=60)

    with ThreadPoolExecutor(max_workers=20) as pool:
        responses = list(pool.map(call, range(20)))

    assert [r.status_code for r in responses] == [200] * 20, [r.text for r in responses]
    assert len({r.content for r in responses}) == 1  # byte-identical result for every caller
    assert sum(r.headers.get("Idempotent-Replayed") != "true" for r in responses) == 1

    body = responses[0].json()
    assert body["summary"] == {"issued": 2, "skipped": 2, "failed": 0}
    after = counts(sql)
    assert after["bulk_operations"] == before["bulk_operations"] + 1
    assert after["certificates"] == before["certificates"] + 2
    assert after["audit_events"] == before["audit_events"] + 2
    issued_ids = [o["certificate_id"] for o in body["outcomes"] if o["outcome"] == "issued"]
    for cert_id in issued_ids:
        assert sql("SELECT COUNT(*) FROM audit_events WHERE certificate_id=? AND action='ISSUE'",
                   (cert_id,))[0][0] == 1

    # Sequential retries afterwards: same stored result, nothing new written.
    for _ in range(3):
        replay = bulk(client, ALICE, "a2-concurrent", {"course_id": cid})
        assert replay.status_code == 200
        assert replay.headers["Idempotent-Replayed"] == "true"
        assert replay.content == responses[0].content
    assert counts(sql) == after


def test_a2_sequential_retry_returns_same_operation(client, sql):
    cid = course_id(client, ALICE, "First Aid 201")
    first = bulk(client, ALICE, "a2-sequential", {"course_id": cid})
    before = counts(sql)
    second = bulk(client, ALICE, "a2-sequential", {"course_id": cid})
    assert first.status_code == second.status_code == 200
    assert "Idempotent-Replayed" not in first.headers
    assert second.headers["Idempotent-Replayed"] == "true"
    assert second.content == first.content
    assert counts(sql) == before


# ---------------------------------------------------------------- A3

def test_a3_same_key_different_payload_is_409_and_keeps_first_result(client, sql):
    safety = course_id(client, ALICE, "Safety 101")
    first_aid = course_id(client, ALICE, "First Aid 201")
    first = bulk(client, ALICE, "a3-key", {"course_id": first_aid})
    assert first.status_code == 200
    stored = sql("SELECT request_hash, result_json FROM bulk_operations WHERE idempotency_key='a3-key'")
    before = counts(sql)

    different_course = bulk(client, ALICE, "a3-key", {"course_id": safety})
    extra_field = bulk(client, ALICE, "a3-key", {"course_id": first_aid, "note": "x"})
    assert different_course.status_code == 409
    assert extra_field.status_code == 409

    assert counts(sql) == before
    assert sql("SELECT request_hash, result_json FROM bulk_operations WHERE idempotency_key='a3-key'") == stored
    # The original request still replays the original result.
    assert bulk(client, ALICE, "a3-key", {"course_id": first_aid}).content == first.content


def test_missing_idempotency_key_is_400(client):
    r = client.post("/api/bulk-issue", headers=ALICE, json={"course_id": 1})
    assert r.status_code == 400


# ---------------------------------------------------------------- A1 (bulk)

def test_a1_cross_tenant_bulk_is_404_and_writes_nothing(client, sql):
    east_course = course_id(client, ALICE, "Safety 101")
    before = counts(sql)
    r = bulk(client, BOB, "a1-cross", {"course_id": east_course})
    missing = bulk(client, BOB, "a1-missing", {"course_id": 999999})
    assert r.status_code == missing.status_code == 404
    assert r.json() == missing.json()
    assert counts(sql) == before
    # The rejected key was not consumed: Bob can use it for his own course.
    west_course = course_id(client, BOB, "First Aid 201")
    assert bulk(client, BOB, "a1-cross", {"course_id": west_course}).status_code == 200


def test_a1_idempotency_keys_are_tenant_scoped(client):
    """Bob reusing a key Alice used must neither 409 nor replay Alice's (East) result."""
    alice = bulk(client, ALICE, "shared-key", {"course_id": course_id(client, ALICE, "First Aid 201")})
    bob = bulk(client, BOB, "shared-key", {"course_id": course_id(client, BOB, "First Aid 201")})
    assert alice.status_code == bob.status_code == 200
    assert "Idempotent-Replayed" not in bob.headers
    assert json.loads(bob.content)["operation_id"] != json.loads(alice.content)["operation_id"]
