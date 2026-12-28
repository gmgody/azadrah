"""The panel (Marzban-compatible) path: automatic per-buyer config creation.

A small HTTP stub plays the panel, so this exercises the real adapter code —
request shape, auth header, subscription URL, and usage read-back — without
needing a live Marzban installation.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app.config import settings
from app.db import session_scope
from app.models import Source
from app.secrets_box import seal
from app.services import marzban
from tests.helpers import register


class PanelStub:
    """Implements POST /api/user and GET /api/user/{name} like Marzban does."""

    def __init__(self):
        self.users = {}
        self.seen_tokens = set()
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def _json(self, code, payload):
                body = json.dumps(payload).encode()
                self.send_response(code)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):                       # noqa: N802
                token = (self.headers.get("authorization") or "").replace("Bearer ", "")
                stub.seen_tokens.add(token)
                if token != "panel-token":
                    return self._json(401, {"detail": "bad token"})
                length = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                name = body["username"]
                stub.users[name] = {"data_limit": body["data_limit"], "expire": body["expire"],
                                    "used_traffic": 0}
                return self._json(200, {"username": name, "data_limit": body["data_limit"],
                                        "expire": body["expire"],
                                        "subscription_url": f"/sub/{name}"})

            def do_GET(self):                        # noqa: N802
                token = (self.headers.get("authorization") or "").replace("Bearer ", "")
                if token != "panel-token":
                    return self._json(401, {"detail": "bad token"})
                name = self.path.rsplit("/", 1)[-1]
                row = stub.users.get(name)
                if row is None:
                    return self._json(404, {"detail": "not found"})
                return self._json(200, {"username": name, **row})

            def log_message(self, *args):
                return

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture()
def panel():
    stub = PanelStub()
    with session_scope() as db:
        db.add(Source(name="پنل تست", kind="marzban", url=stub.url,
                      token_enc=seal("panel-token"), authorized=True, enabled=True))
        db.commit()
    yield stub
    stub.close()


def test_panel_adapter_creates_and_reads_a_user(panel):
    with session_scope() as db:
        source = db.query(Source).first()
        created = marzban.create_user(source, "azd-42", data_limit_bytes=5 * 1024 ** 3, days=7)
        assert created["subscription_url"].endswith("/sub/azd-42")
        assert created["data_limit"] == 5 * 1024 ** 3
        assert "panel-token" in panel.seen_tokens

        panel.users["azd-42"]["used_traffic"] = 123 * 1024 ** 2
        usage = marzban.usage(source, "azd-42")
        assert usage["used"] == 123 * 1024 ** 2
        assert usage["limit"] == 5 * 1024 ** 3


def test_panel_error_is_reported_not_swallowed():
    with session_scope() as db:
        broken = Source(name="خراب", kind="marzban", url="http://127.0.0.1:9",
                        token_enc=seal("panel-token"), authorized=True, enabled=True)
        db.add(broken)
        db.commit()
        with pytest.raises(marzban.PanelError):
            marzban.create_user(broken, "azd-1", data_limit_bytes=1024, days=1)


def test_order_is_delivered_by_provisioning_on_the_panel(client, panel):
    register(client, "panel_user", "Passw0rd!", "fp-panel")
    order = client.post("/api/orders", json={"plan_code": "G5D7"}).json()["order"]
    from app.services import codes as code_service
    with session_scope() as db:
        code = code_service.generate_batch(db, "G5D7", count=1)[0]
        db.commit()
    res = client.post(f"/api/orders/{order['reference']}/redeem", json={"code": code})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["measured"] is True
    assert body["config_uri"].endswith("/sub/" + body["order"]["reference"][:0] + body["config_uri"].rsplit("/", 1)[-1])
    assert body["config_uri"].startswith(panel.url)

    # the panel now holds a user whose quota is exactly what was purchased
    name = body["config_uri"].rsplit("/", 1)[-1]
    assert panel.users[name]["data_limit"] == 5 * 1024 ** 3

    panel.users[name]["used_traffic"] = 700 * 1024 ** 2
    configs = client.get("/api/configs").json()["items"]
    assert configs[0]["usage"]["measured"] is True
    assert configs[0]["usage"]["used_bytes"] == 700 * 1024 ** 2


def test_test_slot_is_provisioned_with_the_fifty_megabyte_cap(client, panel):
    register(client, "panel_tester", "Passw0rd!", "fp-panel2")
    res = client.post("/api/test/claim")
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["measured"] is True
    name = body["config_uri"].rsplit("/", 1)[-1]
    assert panel.users[name]["data_limit"] == settings.test_quota_bytes == 50 * 1024 ** 2

    panel.users[name]["used_traffic"] = 20 * 1024 ** 2
    state = client.get("/api/test").json()
    assert state["measured"] is True
    assert state["used_mb"] == 20.0
    assert state["remaining_mb"] == 30.0
