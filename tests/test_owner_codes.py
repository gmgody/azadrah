"""The owner-side 11-digit issuance that backs the Eitaa hand-off."""
from __future__ import annotations

from tests.helpers import register, seed_stock


def _order(client, plan="G2D1"):
    register(client, "buyer_" + plan.lower())
    created = client.post("/api/orders", json={"plan_code": plan})
    assert created.status_code == 201, created.text
    return created.json()["order"]


def test_owner_issues_one_code_per_order_idempotently(client, owner_headers):
    order = _order(client)

    first = client.post(f"/api/owner/orders/{order['reference']}/code", headers=owner_headers)
    assert first.status_code == 200, first.text
    body = first.json()
    assert len(body["code"]) == 11 and body["code"].isdigit()
    assert body["plan_code"] == "G2D1"
    assert body["reused"] is False

    again = client.post(f"/api/owner/orders/{order['reference']}/code", headers=owner_headers)
    assert again.json()["code"] == body["code"]      # never burns a second code
    assert again.json()["reused"] is True

    listed = client.get("/api/owner/orders", headers=owner_headers).json()
    assert [o for o in listed if o["reference"] == order["reference"]][0]["code_issued"] is True


def test_two_orders_never_get_the_same_code(client, owner_headers):
    a = _order(client)
    b = _order(client)
    code_a = client.post(f"/api/owner/orders/{a['reference']}/code", headers=owner_headers).json()["code"]
    code_b = client.post(f"/api/owner/orders/{b['reference']}/code", headers=owner_headers).json()["code"]
    assert code_a != code_b


def test_issued_code_redeems_and_delivers(client, owner_headers):
    seed_stock()

    order = _order(client)
    code = client.post(f"/api/owner/orders/{order['reference']}/code",
                       headers=owner_headers).json()["code"]

    redeemed = client.post(f"/api/orders/{order['reference']}/redeem", json={"code": code})
    assert redeemed.status_code == 200, redeemed.text
    assert redeemed.json()["config_uri"]

    # single use, and the reservation does not leak to another order
    reused = client.post(f"/api/orders/{order['reference']}/redeem", json={"code": code})
    assert reused.status_code == 409


def test_issuing_needs_the_owner_key(client):
    order = _order(client)
    assert client.post(f"/api/owner/orders/{order['reference']}/code").status_code == 401


def test_unknown_order_is_404(client, owner_headers):
    resp = client.post("/api/owner/orders/AZNOPE00/code", headers=owner_headers)
    assert resp.status_code == 404
