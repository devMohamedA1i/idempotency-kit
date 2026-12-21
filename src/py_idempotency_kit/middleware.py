"""FastAPI middleware enforcing Idempotency-Key."""

from __future__ import annotations

import hashlib
import json

from fastapi import FastAPI
from fastapi.responses import JSONResponse, Response
from starlette.middleware.base import BaseHTTPMiddleware

from .core import MemoryIdempotencyStore, StoredResponse, payload_hash


def _principal_hash(request) -> str:
    raw = request.headers.get("x-api-key") or request.headers.get("x-user-id")
    if not raw:
        return "anonymous"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


class IdempotencyMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, store=None, header_name="Idempotency-Key", paths=None):
        super().__init__(app)
        self.store = store or MemoryIdempotencyStore()
        self.header_name = header_name
        self.paths = set(paths) if paths is not None else None

    async def dispatch(self, request, call_next):
        if request.method in {"GET", "HEAD", "OPTIONS"}:
            return await call_next(request)
        if self.paths is not None and request.url.path not in self.paths:
            return await call_next(request)
        key = request.headers.get(self.header_name)
        if not key:
            return await call_next(request)
        raw_body = await request.body()
        try:
            payload = json.loads(raw_body) if raw_body else {}
        except (json.JSONDecodeError, UnicodeDecodeError):
            payload = {"_raw_sha256": hashlib.sha256(raw_body).hexdigest()}
        scope = f"{request.method}:{request.url.path}:{_principal_hash(request)}"
        acquired = await self.store.acquire(scope, key, payload_hash(payload))
        if acquired.status == "conflict":
            return JSONResponse(
                status_code=409,
                content={"error": "idempotency key reused with a different payload"},
            )
        if acquired.status == "in_progress":
            return JSONResponse(status_code=409, content={"error": "request already in progress"})
        if acquired.status == "replay" and acquired.response is not None:
            saved = acquired.response
            headers = dict(saved.headers)
            headers["Idempotency-Replayed"] = "true"
            return Response(
                content=saved.body,
                status_code=saved.status_code,
                media_type=saved.content_type,
                headers=headers,
            )
        try:
            response = await call_next(request)
            body = b"".join([chunk async for chunk in response.body_iterator])
        except Exception:
            await self.store.fail(scope, key)
            raise
        headers = tuple(
            (k, v)
            for k, v in response.headers.items()
            if k.lower() not in {"content-length", "idempotency-replayed"}
        )
        stored = StoredResponse(
            response.status_code, body, response.media_type or "application/json", headers
        )
        if response.status_code < 500:
            await self.store.complete(scope, key, stored)
        else:
            await self.store.fail(scope, key)
        replay_headers = dict(headers)
        replay_headers["Idempotency-Replayed"] = "false"
        return Response(
            content=body,
            status_code=response.status_code,
            media_type=stored.content_type,
            headers=replay_headers,
        )


def create_demo_app(store=None):
    app = FastAPI(title="py-idempotency-kit demo", version="0.1.0")
    app.add_middleware(IdempotencyMiddleware, store=store)
    state = {"counter": 0, "charges": []}
    app.state.demo_state = state

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.post("/payments")
    async def create_payment(payload: dict):
        state["counter"] += 1
        charge = {"id": state["counter"], "amount": payload.get("amount", 0)}
        state["charges"].append(charge)
        return charge

    return app
