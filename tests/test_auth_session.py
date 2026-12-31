"""Tests for persistent JWT session expiry and sliding token refresh."""

import time
from fastapi.testclient import TestClient

from api.main import app
from api.services.auth_service import (
    ACCESS_TOKEN_EXPIRE_DAYS,
    create_access_token,
    decode_access_token,
)

client = TestClient(app)


def test_default_jwt_expires_in_at_least_30_days():
    assert ACCESS_TOKEN_EXPIRE_DAYS >= 30
    token = create_access_token({"sub": "user-123"})
    payload = decode_access_token(token)
    assert payload is not None
    assert payload["sub"] == "user-123"
    remaining_days = (payload["exp"] - time.time()) / 86400
    assert remaining_days > 29.5


def test_refresh_endpoint_issues_fresh_token_for_valid_session():
    token = create_access_token({"sub": "user-abc"})
    res = client.post("/api/auth/refresh", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    data = res.json()
    assert data["token_type"] == "bearer"
    refreshed_payload = decode_access_token(data["access_token"])
    assert refreshed_payload is not None
    assert refreshed_payload["sub"] == "user-abc"


def test_refresh_endpoint_rejects_unauthenticated_request():
    res = client.post("/api/auth/refresh")
    assert res.status_code == 401
