def test_health_over_real_http_uses_wal(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "journal_mode": "wal"}


def test_static_index_served(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Certificate Admin Console" in r.text


def test_root_serves_vue_app_with_vendored_vue(client):
    """Step 5: GET / serves the single-file Vue app, and the vendored Vue build it loads."""
    r = client.get("/")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert '<div id="app">' in r.text
    assert '<script src="vendor/vue.global.prod.js"></script>' in r.text
    assert "createApp(" in r.text and ".mount('#app')" in r.text

    vue = client.get("/vendor/vue.global.prod.js")
    assert vue.status_code == 200
    assert vue.text.startswith("/**\n* vue v3.5.13")
