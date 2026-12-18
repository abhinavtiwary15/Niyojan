"""Shared helpers for integration, concurrency, and recovery tests."""
from __future__ import annotations

import hashlib
import json
from typing import Any
import uuid


def sha256_hex(secret: str) -> str:
    return hashlib.sha256(secret.encode("ascii")).hexdigest()


def invoke_http(
    handler: Any,
    method: str,
    path: str,
    body: dict[str, Any] | str | None = None,
    token: str | None = None,
    idem_key: str | None = None,
    query: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any] | None]:
    headers: dict[str, str] = {}
    if body is not None:
        headers["Content-Type"] = "application/json"
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    if idem_key is not None:
        headers["Idempotency-Key"] = idem_key
    event = {
        "version": "2.0",
        "rawPath": f"/v1{path}",
        "rawQueryString": "",
        "headers": headers,
        "queryStringParameters": query or {},
        "requestContext": {
            "http": {"method": method, "path": f"/v1{path}"},
            "stage": "$default",
        },
        "body": json.dumps(body) if isinstance(body, dict) else body,
        "isBase64Encoded": False,
    }
    resp = handler(event, None)
    parsed = json.loads(resp["body"]) if resp.get("body") else None
    return resp["statusCode"], parsed


def create_demo_round(handler: Any, *, mode: str = "demo") -> tuple[str, dict[str, str]]:
    round_id = str(uuid.uuid4())
    tokens = {
        "coordinator": f"coord-{uuid.uuid4()}",
        "v1": f"v1-{uuid.uuid4()}",
        "v2": f"v2-{uuid.uuid4()}",
    }
    status, _ = invoke_http(
        handler,
        "POST",
        "/rounds",
        {
            "roundId": round_id,
            "tokenHashes": {k: sha256_hex(v) for k, v in tokens.items()},
            "initial": {"mode": mode},
        },
    )
    assert status == 201
    return round_id, tokens
