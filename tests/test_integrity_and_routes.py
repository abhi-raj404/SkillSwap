import re
import pytest

from app import create_app, _csv_safe
import config
import db


def _extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    if match is None:
        match = re.search(r'name="csrf-token"\s+content="([^"]+)"', html)
    assert match is not None, "csrf_token missing from HTML"
    return match.group(1)


def test_scenario_14_persistence_across_app_restart(db_path):
    app1 = create_app({"DATABASE_PATH": db_path, "TESTING": True})
    client1 = app1.test_client()

    # Home page opens without sign-in and displays Roll No. badge
    resp = client1.get("/")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert f'<div id="enrolment-badge">Roll No. {config.ENROLMENT_ID}</div>' in html
    csrf1 = _extract_csrf(html)

    # Switch to Sana (10 credits) and book Excel Formulas Workshop (3 credits)
    client1.post(
        "/switch-member",
        data={"member_id": "6", "csrf_token": csrf1},
        follow_redirects=True,
    )
    detail = client1.get("/offer/14").get_data(as_text=True)
    assert "Excel Formulas Workshop" in detail

    match = re.search(r'action="/book/(\d+)"', detail)
    assert match is not None
    slot_id = match.group(1)

    # PRG: POST /book/<slot_id> redirects to GET /bookings/<code>
    book_resp = client1.post(
        f"/book/{slot_id}",
        data={"csrf_token": csrf1},
        follow_redirects=False,
    )
    assert book_resp.status_code == 302
    assert "/bookings/SS-" in book_resp.headers["Location"]

    confirm_resp = client1.get(book_resp.headers["Location"])
    assert confirm_resp.status_code == 200
    assert "7 credits" in confirm_resp.get_data(as_text=True)

    # Refreshing the confirmation URL is safe and idempotent
    assert client1.get(book_resp.headers["Location"]).status_code == 200

    # Other members cannot view Sana's booking confirmation
    client1.post("/switch-member", data={"member_id": "1", "csrf_token": csrf1})
    assert client1.get(book_resp.headers["Location"]).status_code == 403

    # Simulate server restart with a brand new app instance pointing to same SQLite file
    app2 = create_app({"DATABASE_PATH": db_path, "TESTING": True})
    client2 = app2.test_client()
    home2 = client2.get("/")
    csrf2 = _extract_csrf(home2.get_data(as_text=True))
    client2.post("/switch-member", data={"member_id": "6", "csrf_token": csrf2})

    wallet_html = client2.get("/wallet").get_data(as_text=True)
    assert "7" in wallet_html
    assert "Excel Formulas Workshop" in wallet_html

    integrity_html = client2.get("/admin/integrity").get_data(as_text=True)
    assert "ALL CHECKS PASS" in integrity_html


def test_landing_page_routes_and_static_assets(db_path):
    app = create_app({"DATABASE_PATH": db_path, "TESTING": True})
    client = app.test_client()

    home = client.get("/")
    assert home.status_code == 200
    home_html = home.get_data(as_text=True)
    assert home_html.count("Teach a little. Learn a lot.") == 1
    assert "Browse Marketplace" in home_html
    assert "Credit Wallet" in home_html
    assert "Open Sessions" in home_html
    assert 'id="category"' not in home_html
    assert 'id="confirm-dialog"' in home_html
    assert 'id="theme-toggle"' in home_html
    assert "Skip to main content" in home_html

    # Security headers & strict CSP
    assert home.headers["X-Content-Type-Options"] == "nosniff"
    assert home.headers["X-Frame-Options"] == "DENY"
    assert "script-src 'self'" in home.headers["Content-Security-Policy"]

    mkt = client.get("/marketplace")
    assert mkt.status_code == 200
    mkt_html = mkt.get_data(as_text=True)
    assert "Skill Marketplace" in mkt_html
    assert 'id="category"' in mkt_html
    assert "Suggested for Aarav Mehta" in mkt_html
    assert client.get("/static/style.css").status_code == 200
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/theme-init.js").status_code == 200
    assert client.get("/static/favicon.svg").status_code == 200
    assert client.get("/static/images/peer-exchange.jpg").status_code == 200
    assert client.get("/static/images/exchange-cycle.svg").status_code == 200
    assert "peer-exchange.jpg" in home_html
    assert "exchange-cycle.svg" in home_html

    health_resp = client.get("/health")
    assert health_resp.status_code == 200
    assert health_resp.get_json()["status"] == "ok"

    cal_resp = client.get("/my-sessions?view=calendar")
    assert cal_resp.status_code == 200
    assert "calendar-day-card" in cal_resp.get_data(as_text=True)

    lb_resp = client.get("/leaderboard")
    assert lb_resp.status_code == 200
    lb_html = lb_resp.get_data(as_text=True)
    assert "Mentors" in lb_html
    assert "Aarav Mehta" in lb_html
    assert "Diya Nair" in lb_html

    assert client.get("/mentor").status_code == 200
    assert client.get("/wallet/export.csv").status_code == 200


def test_csrf_and_open_redirect_protection(db_path):
    app = create_app({"DATABASE_PATH": db_path, "TESTING": True})
    client = app.test_client()
    html = client.get("/").get_data(as_text=True)
    csrf = _extract_csrf(html)

    # POST without CSRF token is rejected
    bad = client.post("/switch-member", data={"member_id": "2"})
    assert bad.status_code == 403

    # Open redirect attempts fall back to '/'
    redir = client.post(
        "/switch-member",
        data={"member_id": "2", "csrf_token": csrf, "next": "//evil.example.com/phish"},
    )
    assert redir.status_code == 302
    assert redir.headers["Location"] == "/"


def test_production_mode_separates_demo_and_protects_admin(db_path):
    app = create_app(
        {
            "DATABASE_PATH": db_path,
            "TESTING": True,
            "DEMO_MODE": False,
            "ADMIN_TOKEN": "super-secret-admin-token",
        }
    )
    client = app.test_client()

    # No demo members are auto-seeded when DEMO_MODE is False
    conn = db.get_connection(db_path=db_path, testing=True)
    try:
        cnt = conn.execute("SELECT COUNT(*) AS c FROM members;").fetchone()["c"]
        assert cnt == 0
    finally:
        conn.close()

    home = client.get("/")
    assert home.status_code == 200
    html = home.get_data(as_text=True)
    assert "Demo workspace" not in html
    assert "Reset" not in html or 'action="/admin/reset"' not in html
    csrf = _extract_csrf(html)

    # Member switcher disabled when DEMO_MODE=False
    assert client.post("/switch-member", data={"member_id": "1", "csrf_token": csrf}).status_code == 403

    # Admin endpoints blocked without token
    assert client.get("/admin/integrity").status_code == 403
    assert client.post("/admin/reset", data={"csrf_token": csrf}).status_code == 403

    # Admin endpoints succeed with valid X-Admin-Token
    ok_integrity = client.get(
        "/admin/integrity", headers={"X-Admin-Token": "super-secret-admin-token"}
    )
    assert ok_integrity.status_code == 200


def test_production_requires_env_secret_key(monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.setattr(config, "IS_PRODUCTION", True)
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        config.get_secret_key(testing=False)


def test_csv_formula_neutralization_and_pg_qmark_translation():
    assert _csv_safe("=CMD('calc')") == "'=CMD('calc')"
    assert _csv_safe("+1+1") == "'+1+1"
    assert _csv_safe("-2+3") == "'-2+3"
    assert _csv_safe("@SUM(A1)") == "'@SUM(A1)"
    assert _csv_safe("Python Basics") == "Python Basics"

    sql = "SELECT * FROM offers WHERE title = ? AND note = 'why?' AND id = ?;"
    assert (
        db.translate_qmarks_to_pg(sql)
        == "SELECT * FROM offers WHERE title = %s AND note = 'why?' AND id = %s;"
    )


def test_pg_parameterized_queries_pin_transaction_outside_tx():
    log: list[tuple[str, tuple]] = []

    class FakeCursor:
        def __init__(self):
            self.description = [("total",)]
            self._rows = [(42,)]

        def execute(self, sql, params=()):
            log.append((sql, tuple(params)))

        def fetchone(self):
            return self._rows[0]

    class FakeRawConn:
        def cursor(self):
            return FakeCursor()

    pg_conn = db.DBConnection("postgres", FakeRawConn())

    # Parameterized standalone read wraps in BEGIN / COMMIT so PgBouncer pins the backend
    row = pg_conn.execute("SELECT ? AS total;", (42,)).fetchone()
    assert row["total"] == 42
    assert [s for s, _ in log] == ["BEGIN;", "SELECT %s AS total;", "COMMIT;"]

    # Parameterless simple query skips extra BEGIN / COMMIT
    log.clear()
    pg_conn.execute("SELECT 1;")
    assert [s for s, _ in log] == ["SELECT 1;"]

    # Inside transaction(), queries reuse the active transaction without nesting
    log.clear()
    with db.transaction(pg_conn):
        new_id = pg_conn.insert_returning_id(
            "INSERT INTO members (name) VALUES (?);", ("Test",)
        )
        assert new_id == 42
    assert [s for s, _ in log] == [
        "BEGIN;",
        "SELECT pg_advisory_xact_lock(2601040079);",
        "INSERT INTO members (name) VALUES (%s) RETURNING id;",
        "COMMIT;",
    ]
