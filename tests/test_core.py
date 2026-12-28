"""Pricing, codes, auth/single-account, orders, delivery, AI, owner console."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from app.config import settings
from app.db import session_scope
from app.models import Code, Config, Order, Source
from app.services import codes as code_service
from app.services import inventory, pricing
from app.services.ai import PROVIDERS

from tests.helpers import add_config, add_source, register


# --------------------------------------------------------------- pricing ----
def test_price_anchor_and_catalogue():
    assert pricing.price_for(2, 1) == 500_000          # the owner's anchor
    plans = pricing.catalogue()
    assert len(plans) == len(settings.volumes_gb) * len(settings.durations_days) == 28
    assert {p["gb"] for p in plans} == set(settings.volumes_gb)
    assert {p["days"] for p in plans} == set(settings.durations_days)


def test_price_is_monotonic_and_sane():
    assert pricing.price_for(10, 1) > pricing.price_for(2, 1)
    assert pricing.price_for(2, 30) > pricing.price_for(2, 1)
    assert pricing.price_for(100, 30) > pricing.price_for(50, 30)
    # the top plan must not explode linearly (2 GB/1d * 50 * 30 = 750M)
    assert pricing.price_for(100, 30) < 30_000_000


def test_plan_code_roundtrip():
    assert pricing.parse_plan("G10D30") == (10, 30)
    assert pricing.parse_plan("nope") is None
    assert pricing.plan_or_none("G3D1") is None        # not in the configured grid
    assert pricing.plan_or_none("G2D1")["price_toman"] == 500_000


# ----------------------------------------------------------------- codes ----
def test_code_format_is_eleven_digits_with_luhn():
    code = code_service.build("10001", 7)
    assert code.isdigit() and len(code) == 11
    assert code_service.is_valid(code)
    assert not code_service.is_valid(code[:-1] + str((int(code[-1]) + 1) % 10))


def test_code_accepts_persian_digits_and_spacing():
    code = code_service.build("10001", 12)
    persian = code.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
    spaced = " ".join([persian[:5], persian[5:10], persian[10]])
    assert code_service.normalize(spaced) == code
    assert code_service.is_valid(spaced)


def test_random_guesses_are_mostly_rejected():
    import random
    random.seed(7)
    accepted = sum(1 for _ in range(4000)
                   if code_service.is_valid("".join(str(random.randint(0, 9)) for _ in range(11))))
    assert accepted < 600          # ~10% (Luhn), not 100%


def test_codes_are_stored_hashed_never_plaintext():
    with session_scope() as db:
        plain = code_service.generate_batch(db, "G2D1", count=5)
        db.commit()
        rows = db.query(Code).all()
        stored = {row.code_hash for row in rows}
        assert len(stored) == 5
        for code in plain:
            assert code not in stored                       # hash, not the code
            assert code_service.code_hash(code) in stored


# ------------------------------------------------------------------ auth ----
def test_register_login_and_single_account(client):
    first = register(client, "ali_77", "Passw0rd!", "fp-1")
    assert first.status_code == 201, first.text
    assert first.json()["user"]["username"] == "ali_77"

    again = register(client, "ali_99", "Passw0rd!", "fp-1")
    assert again.status_code == 409                     # same device ⇒ refused
    assert "حساب" in again.json()["detail"]

    login = client.post("/api/auth/login", json={"username": "ali_77", "password": "Passw0rd!"})
    assert login.status_code == 200
    assert client.get("/api/auth/me").status_code == 200


def test_single_account_survives_cookie_loss(client):
    """Clearing the cookie must not buy a second account: the fingerprint is bound too."""
    from fastapi.testclient import TestClient
    from app.main import app
    register(client, "maryam", "Passw0rd!", "fp-shared")
    with TestClient(app) as fresh:                      # brand new cookie jar, same browser
        res = register(fresh, "maryam2", "Passw0rd!", "fp-shared")
        assert res.status_code == 409


def test_wrong_password_and_device_hint(client):
    register(client, "sara", "Passw0rd!", "fp-sara")
    assert client.post("/api/auth/login",
                       json={"username": "sara", "password": "wrong-pass"}).status_code == 401
    hint = client.get("/api/auth/device", params={"fingerprint": "fp-sara"}).json()
    assert hint["has_account"] is True and hint["username"] == "sara"


def test_me_requires_session(client):
    assert client.get("/api/auth/me").status_code == 401


# --------------------------------------------------------------- delivery ----
def test_test_slot_requires_stock_then_delivers_once(client):
    register(client, "reza", "Passw0rd!", "fp-reza")
    assert client.post("/api/test/claim").status_code == 409      # no stock yet

    with session_scope() as db:
        source = add_source(db)
        add_config(db, source.id, "vless://uuid@45.12.34.56:443#DE-1")
    res = client.post("/api/test/claim")
    assert res.status_code == 201, res.text
    assert res.json()["config_uri"].startswith("vless://")

    state = client.get("/api/test").json()
    assert state["claimed"] is True
    assert state["quota_bytes"] == settings.test_quota_bytes == 50 * 1024 * 1024
    assert state["remaining_bytes"] == settings.test_quota_bytes
    assert state["measured"] is False                    # no panel ⇒ honest "not measured"

    assert client.post("/api/test/claim").status_code == 409      # one slot per account

    reported = client.post("/api/test/report", json={"megabytes": 12.5}).json()
    assert reported["used_bytes"] == int(12.5 * 1024 * 1024)
    assert client.get("/api/test").json()["remaining_bytes"] < settings.test_quota_bytes


def test_order_flow_with_code_delivers_config(client):
    register(client, "kimia", "Passw0rd!", "fp-kimia")
    plan = pricing.plan_or_none("G5D7")
    order = client.post("/api/orders", json={"plan_code": "G5D7"}).json()
    assert order["order"]["status"] == "awaiting_payment"
    assert order["payment"]["card_number"] == settings.card_number
    assert order["payment"]["amount_toman"] == plan["price_toman"]
    reference = order["order"]["reference"]

    with session_scope() as db:
        plain = code_service.generate_batch(db, "G5D7", count=1)[0]
        source = add_source(db)
        add_config(db, source.id, "vless://uuid@45.12.34.56:443#DE-2")
        db.commit()

    # a code for another plan must be refused
    with session_scope() as db:
        other = code_service.generate_batch(db, "G2D1", count=1)[0]
        db.commit()
    assert client.post(f"/api/orders/{reference}/redeem",
                       json={"code": other}).status_code == 422

    res = client.post(f"/api/orders/{reference}/redeem", json={"code": plain})
    assert res.status_code == 200, res.text
    assert res.json()["config_uri"].startswith("vless://")
    assert client.get("/api/orders").json()[0]["status"] == "delivered"

    # the same code cannot be used on a second order
    second = client.post("/api/orders", json={"plan_code": "G5D7"}).json()["order"]["reference"]
    assert client.post(f"/api/orders/{second}/redeem", json={"code": plain}).status_code == 422


def test_out_of_stock_does_not_consume_the_code(client):
    register(client, "omid", "Passw0rd!", "fp-omid")
    reference = client.post("/api/orders", json={"plan_code": "G2D1"}).json()["order"]["reference"]
    with session_scope() as db:
        plain = code_service.generate_batch(db, "G2D1", count=1)[0]
        db.commit()
    res = client.post(f"/api/orders/{reference}/redeem", json={"code": plain})
    assert res.status_code == 409
    with session_scope() as db:
        row = db.query(Code).filter(Code.plan_code == "G2D1").first()
        assert row.used_at is None                       # untouched, still usable
        assert db.query(Order).filter(Order.reference == reference).first().status == "awaiting_payment"


def test_bad_code_is_rejected_without_touching_stock(client):
    register(client, "neda", "Passw0rd!", "fp-neda")
    reference = client.post("/api/orders", json={"plan_code": "G2D1"}).json()["order"]["reference"]
    assert client.post(f"/api/orders/{reference}/redeem",
                       json={"code": "12345678901"}).status_code == 422
    assert client.post(f"/api/orders/{reference}/redeem",
                       json={"code": "999"}).status_code == 422


# -------------------------------------------------------------- inventory ----
def test_inventory_only_approves_after_a_successful_probe(monkeypatch):
    with session_scope() as db:
        source = add_source(db)
        add_config(db, source.id, "vless://u@45.12.34.56:443#A", status="pending", sellable=False)
        monkeypatch.setattr(inventory, "fetch_source",
                            lambda s, limit=None: ([inventory.parse_line("vless://u@45.12.34.56:443#A")], ""))
        monkeypatch.setattr(inventory, "probe", lambda host, port, attempts=None, timeout=None: (True, 12.0))
        summary = inventory.refresh_all(db)
        assert summary["approved"] >= 1
        row = db.query(Config).first()
        assert row.status == "approved" and row.sellable is True


def test_failed_probes_retire_configs(monkeypatch):
    with session_scope() as db:
        source = add_source(db)
        add_config(db, source.id, "vless://u@45.12.34.56:443#B")
        monkeypatch.setattr(inventory, "fetch_source",
                            lambda s, limit=None: ([inventory.parse_line("vless://u@45.12.34.56:443#B")], ""))
        monkeypatch.setattr(inventory, "probe", lambda *a, **k: (False, 0.0))
        for _ in range(settings.failure_threshold):
            inventory.refresh_all(db)
        row = db.query(Config).first()
        assert row.status == "retired" and row.sellable is False and row.in_inventory is False
        assert inventory.stats(db)["available"] == 0


def test_unauthorised_sources_are_ignored(monkeypatch):
    with session_scope() as db:
        add_source(db, name="بدون مجوز", authorized=False)
        monkeypatch.setattr(inventory, "fetch_source", lambda s, limit=None: (_ for _ in ()).throw(AssertionError("must not fetch")))
        summary = inventory.refresh_all(db)
        assert summary["skipped"] == 1 and summary["sources"] == 0


def test_probe_really_connects_to_a_local_socket():
    import socket
    with socket.socket() as srv:
        srv.bind(("127.0.0.1", 0))
        srv.listen(5)
        port = srv.getsockname()[1]
        ok, latency = inventory.probe("127.0.0.1", port, attempts=1, timeout=1.5)
        assert ok and latency >= 0
    ok, _ = inventory.probe("127.0.0.1", 9, attempts=1, timeout=0.4)   # closed port
    assert ok is False


def test_subscription_parsing_handles_real_shapes():
    vmess = "vmess://" + __import__("base64").b64encode(
        json.dumps({"add": "5.6.7.8", "port": "8080", "ps": "US"}).encode()).decode()
    rows = [inventory.parse_line(x) for x in [
        "vless://u@example.com:443?security=reality#DE",
        "trojan://p@1.2.3.4:8443#NL",
        vmess,
        "ss://YWVzLTI1Ni1nY206cGFzcw==@9.9.9.9:8388#SS",
        "http://not-a-config",
    ]]
    assert [r["protocol"] if r else None for r in rows] == ["vless", "trojan", "vmess", "ss", None]
    assert rows[0]["host"] == "example.com" and rows[0]["port"] == 443
    assert inventory.host_allowed("192.168.0.4")[0] is False
    assert inventory.host_allowed("127.0.0.1")[0] is False
    assert inventory.host_allowed("45.12.34.56")[0] is True


# --------------------------------------------------------------------- ai ----
def test_ai_without_keys_degrades_honestly(client):
    register(client, "aiuser", "Passw0rd!", "fp-ai")
    status = client.get("/api/ai/status").json()
    assert status["ready"] is False
    res = client.post("/api/ai/chat", json={"message": "سلام"})
    assert res.status_code == 503
    assert "هوش مصنوعی" in res.json()["detail"]["error"]


def test_ai_uses_a_configured_provider_and_records_usage(client, monkeypatch):
    register(client, "aiuser2", "Passw0rd!", "fp-ai2")
    with _fake_openai() as url:
        with session_scope() as db:
            from app.models import Setting
            from app.secrets_box import seal
            db.add(Setting(key="ai_base:openai", value=seal(url)))
            db.add(Setting(key="ai_key:openai", value=seal("sk-test")))
            db.commit()
        assert "openai" in client.get("/api/ai/status").json()["configured_providers"]
        res = client.post("/api/ai/chat", json={"message": "سلام"})
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["provider"] == "openai" and "سلام" in body["reply"]
        assert body["ai_remaining"] == settings.ai_daily_limit - 1


def test_ai_falls_back_to_the_next_provider(client):
    register(client, "aiuser3", "Passw0rd!", "fp-ai3")
    with session_scope() as db:
        from app.models import Setting
        from app.secrets_box import seal
        db.add(Setting(key="ai_base:openai", value=seal("http://127.0.0.1:9/v1")))   # dead
        db.add(Setting(key="ai_key:openai", value=seal("sk-dead")))
        db.commit()
    with _fake_openai() as url:
        with session_scope() as db:
            from app.models import Setting
            from app.secrets_box import seal
            db.add(Setting(key="ai_base:groq", value=seal(url + "/v1")))
            db.add(Setting(key="ai_key:groq", value=seal("gsk-test")))
            db.commit()
        res = client.post("/api/ai/chat", json={"message": "تست جایگزین", "provider": "openai"})
        assert res.status_code == 200, res.text
        assert res.json()["provider"] == "groq"
        assert res.json()["fallback_used"] is True


def test_ai_catalogue_lists_twenty_plus_providers(client):
    data = client.get("/api/ai/catalog").json()
    assert data["count"] >= 20
    assert len(PROVIDERS) == data["count"]
    assert any(p["free_tier"] for p in data["providers"])


class _fake_openai:
    """A tiny OpenAI-compatible server, so the AI path is tested without a key."""

    def __enter__(self):
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):                       # noqa: N802
                length = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                user = [m for m in body.get("messages", []) if m["role"] == "user"]
                payload = json.dumps({
                    "choices": [{"message": {"content": "پاسخ آزمایشی به: " +
                                             (user[-1]["content"] if user else "")}}],
                    "usage": {"prompt_tokens": 11, "completion_tokens": 7},
                }).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):            # silence the test output
                return

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        return self.url

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


# ------------------------------------------------------------------ owner ----
def test_owner_console_needs_the_key(client, owner_headers):
    assert client.get("/api/owner/stats", headers={"X-Owner-Key": "wrong"}).status_code == 401
    stats = client.get("/api/owner/stats", headers=owner_headers)
    assert stats.status_code == 200
    assert "inventory" in stats.json()


def test_owner_can_add_a_source_and_generate_codes(client, owner_headers, monkeypatch):
    res = client.post("/api/owner/sources", headers=owner_headers,
                      json={"name": "پنل", "kind": "subscription", "url": "https://example.com/sub"})
    assert res.status_code == 201
    made = client.post("/api/owner/codes/generate", headers=owner_headers,
                       json={"plan_code": "G2D1", "count": 3})
    assert made.status_code == 201
    csv_res = client.get("/api/owner/codes/G2D1.csv", headers=owner_headers)
    assert csv_res.status_code == 200 and "G2D1" in csv_res.text


def test_health_and_mirrors(client):
    health = client.get("/api/health").json()
    assert health["status"] == "ok"
    assert set(health["engine"]) >= {"scheduler_alive", "interval_seconds", "last_cycle_at"}
    mirrors = client.get("/api/mirrors").json()
    assert "limits" in mirrors and "اینترنت ملی" in mirrors["limits"]


def test_bootstrap_payload(client):
    boot = client.get("/api/bootstrap").json()
    assert boot["payment"]["card_number"] == "6037991928521081"
    assert boot["payment"]["eitaa_id"] == "Tp11zz"
    assert boot["test_quota_mb"] == 50.0
    assert boot["anchor"]["price_toman"] == 500_000


def test_no_plaintext_card_leak_in_orders_for_other_users(client):
    register(client, "user_a1", "Passw0rd!", "fp-a1")
    ref = client.post("/api/orders", json={"plan_code": "G2D1"}).json()["order"]["reference"]
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as other:
        register(other, "user_a2", "Passw0rd!", "fp-a2")
        assert other.post(f"/api/orders/{ref}/redeem", json={"code": "10001000073"}).status_code == 404


def test_security_headers_and_csp(client):
    res = client.get("/")
    assert res.status_code == 200
    assert "script-src 'self'" in res.headers["content-security-policy"]
    assert res.headers["x-content-type-options"] == "nosniff"


def test_github_sources_are_registered_once_and_stay_sellable(monkeypatch):
    from app.seed import ensure_github_sources
    monkeypatch.setattr(settings, "auto_github", True)
    monkeypatch.setattr(settings, "github_sources",
                        ("https://raw.githubusercontent.com/x/y/main/a.txt",))
    with session_scope() as db:
        assert ensure_github_sources(db) == ["https://raw.githubusercontent.com/x/y/main/a.txt"]
        db.commit()
        assert ensure_github_sources(db) == []            # idempotent across restarts
        source = db.query(Source).filter(Source.kind == "github").one()
        assert source.authorized is True and source.enabled is True
        # a probed config from a github source is deliverable, unlike the demo feed
        add_config(db, source.id, "vless://g@45.12.34.57:443#GH", status="pending", sellable=False)
        monkeypatch.setattr(inventory, "fetch_source",
                            lambda s, limit=None: ([inventory.parse_line("vless://g@45.12.34.57:443#GH")], ""))
        monkeypatch.setattr(inventory, "probe", lambda *a, **k: (True, 21.0))
        inventory.refresh_all(db)
        row = db.query(Config).filter(Config.uri.like("%#GH")).one()
        assert row.status == "approved" and row.sellable is True


def test_truncated_source_read_never_prunes_the_inventory(monkeypatch):
    """A capped read must not retire configs that simply fell outside the cap."""
    with session_scope() as db:
        source = add_source(db)
        add_config(db, source.id, "vless://t1@45.12.34.58:443#T1")
        add_config(db, source.id, "vless://t2@45.12.34.59:443#T2")
        monkeypatch.setattr(settings, "max_configs_per_source", 1)
        monkeypatch.setattr(inventory, "fetch_source",
                            lambda s, limit=None: ([inventory.parse_line("vless://t1@45.12.34.58:443#T1")], ""))
        monkeypatch.setattr(inventory, "probe", lambda *a, **k: (True, 15.0))
        inventory.refresh_all(db)
        kept = {row.uri.rsplit("#", 1)[-1]: row.status for row in db.query(Config).all()}
        assert kept["T1"] != "retired"
        assert kept["T2"] != "retired"        # not pruned just because the read was capped
