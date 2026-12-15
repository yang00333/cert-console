"""A5: same UTC instant shows tenant-local date/time; sorting uses the local calendar date."""
import pytest

from app.queries import SORT_COLUMNS, order_by_clause
from tests.conftest import ALICE, BOB, find_cert


def test_same_utc_instant_shows_local_time_per_tenant(client):
    east = find_cert(client, ALICE, "Casey Kim", "Safety 101")
    west = find_cert(client, BOB, "Casey Kim", "Safety 101")
    assert (east["issue_date"], east["issued_at_local"]) == ("2026-01-11", "2026-01-11 00:30")
    assert (west["issue_date"], west["issued_at_local"]) == ("2026-01-10", "2026-01-10 21:30")

    east_detail = client.get(f"/api/certificates/{east['id']}", headers=ALICE).json()
    assert east_detail["issued_at_utc"] == "2026-01-10T13:30:00Z"
    assert east_detail["issued_at_local"] == "2026-01-11 00:30"
    assert east_detail["tz"] == "Australia/Sydney"


def test_issue_date_sort_uses_local_calendar_date(client):
    """East: Alex (UTC 2026-01-11, lower id) and Casey (UTC 2026-01-10) share local date
    2026-01-11. Local-date sort ties them and breaks by id -> Alex first. A UTC sort would put
    Casey first."""
    items = client.get("/api/certificates", headers=ALICE,
                       params={"sort": "issue_date", "order": "asc"}).json()["items"]
    names = [c["learner_name"] for c in items]
    assert names.index("Alex Lee") < names.index("Casey Kim")
    assert [c["issue_date"] for c in items] == sorted(c["issue_date"] for c in items)

    west = client.get("/api/certificates", headers=BOB,
                      params={"sort": "issue_date", "order": "asc"}).json()["items"]
    assert [c["learner_name"] for c in west][:2] == ["Casey Kim", "Alex Lee"]


@pytest.mark.parametrize("sort", sorted(SORT_COLUMNS))
@pytest.mark.parametrize("order", ["asc", "desc"])
def test_every_order_by_ends_with_id_tiebreaker(sort, order):
    """Explicit check (AGENTS.md rule 7): two equal exports can't detect a missing tiebreaker."""
    assert order_by_clause(sort, order).endswith(f", c.id {order.upper()}")


def test_unknown_sort_is_rejected(client):
    r = client.get("/api/certificates", headers=ALICE, params={"sort": "id; DROP TABLE x"})
    assert r.status_code == 400


def test_like_wildcards_are_literal(client):
    r = client.get("/api/certificates", headers=ALICE, params={"q": "%"})
    assert r.json()["total"] == 0
