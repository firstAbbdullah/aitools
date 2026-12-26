"""منجزي كتطبيق: the service worker at the root and the manifest."""


def test_service_worker_and_manifest(make_user):
    c, _ = make_user()
    r = c.get("/sw.js")
    assert r.status_code == 200 and "javascript" in r.headers["content-type"]
    assert r.headers["cache-control"] == "no-cache" and r.headers["service-worker-allowed"] == "/"
    m = c.get("/manifest.webmanifest").json()
    assert m["display"] == "standalone" and m["scope"] == "/" and m["dir"] == "rtl"
    page = c.get("/classes").text
    assert "js/offline.js" in page and 'id="account-install"' in page
