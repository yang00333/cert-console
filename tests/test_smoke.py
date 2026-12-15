def test_health_over_real_http_uses_wal(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "journal_mode": "wal"}


def test_static_index_served(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Certificate Admin Console" in r.text
