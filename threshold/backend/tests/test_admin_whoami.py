"""GET /api/v1/admin/whoami: the /admin page's token check."""
from __future__ import annotations

WHOAMI = "/api/v1/admin/whoami"


def test_whoami_closed_when_admin_token_unset(client) -> None:
    for headers in ({}, {"X-Admin-Token": "anything"}):
        resp = client.get(WHOAMI, headers=headers)
        assert resp.status_code == 403
        assert "anything" not in resp.text


def test_whoami_rejects_missing_and_wrong_token(client, admin_token) -> None:
    missing = client.get(WHOAMI)
    wrong = client.get(WHOAMI, headers={"X-Admin-Token": "wrong-token-value"})
    assert missing.status_code == 403 and wrong.status_code == 403
    # Same body for missing and wrong, and neither echoes the sent or the real token.
    assert missing.json() == wrong.json()
    assert "wrong-token-value" not in wrong.text
    assert admin_token not in wrong.text and admin_token not in missing.text


def test_whoami_ok_with_token(client, admin_token) -> None:
    resp = client.get(WHOAMI, headers={"X-Admin-Token": admin_token})
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}
    assert resp.headers.get("cache-control") == "no-store"


def test_whoami_403_matches_other_admin_endpoints(client, admin_token) -> None:
    """The check reveals nothing beyond what a guarded write already answers."""
    bad = {"X-Admin-Token": "wrong"}
    assert client.get(WHOAMI, headers=bad).json() == client.post("/api/v1/admin/score-update", headers=bad).json()


def test_whoami_403_matches_other_admin_endpoints_when_unset(client) -> None:
    assert client.get(WHOAMI).json() == client.post("/api/v1/admin/score-update").json()


def test_whoami_token_not_accepted_in_query(client, admin_token) -> None:
    assert client.get(f"{WHOAMI}?x_admin_token={admin_token}").status_code == 403
    assert client.get(f"{WHOAMI}?X-Admin-Token={admin_token}").status_code == 403
