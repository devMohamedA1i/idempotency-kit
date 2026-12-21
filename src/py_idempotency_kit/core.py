"""In-memory and Redis-backed idempotency records."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import time
from dataclasses import dataclass


def payload_hash(payload):
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class StoredResponse:
    status_code: int
    body: bytes
    content_type: str = "application/json"
    headers: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class AcquireResult:
    status: str  # created, replay, conflict, in_progress
    response: StoredResponse | None = None


@dataclass
class _Record:
    payload_hash: str
    state: str
    created_at: float
    response: StoredResponse | None = None


class MemoryIdempotencyStore:
    def __init__(self, ttl_seconds=3600.0, clock=time.time):
        self.ttl_seconds = float(ttl_seconds)
        self.clock = clock
        self._records = {}
        self._lock = asyncio.Lock()

    def _expired(self, record):
        return self.ttl_seconds > 0 and self.clock() - record.created_at > self.ttl_seconds

    async def acquire(self, scope, key, digest):
        async with self._lock:
            ident = (scope, key)
            record = self._records.get(ident)
            if record is not None and self._expired(record):
                del self._records[ident]
                record = None
            if record is None:
                self._records[ident] = _Record(digest, "in_progress", self.clock())
                return AcquireResult("created")
            if not hmac.compare_digest(record.payload_hash, digest):
                return AcquireResult("conflict")
            if record.state == "completed" and record.response is not None:
                return AcquireResult("replay", record.response)
            return AcquireResult("in_progress")

    async def complete(self, scope, key, response):
        async with self._lock:
            record = self._records.get((scope, key))
            if record is not None:
                record.state = "completed"
                record.response = response
                record.created_at = self.clock()

    async def fail(self, scope, key):
        async with self._lock:
            self._records.pop((scope, key), None)


class RedisIdempotencyStore:
    """Store records in Redis hashes.

    The client is only needed when this class is used, so importing the package
    does not require a Redis server. A minimal async client with
    ``get``, ``set(nx=True)`` and ``delete`` methods is sufficient.
    """

    def __init__(self, client, ttl_seconds=3600, prefix="idempotency:"):
        self.client = client
        self.ttl_seconds = int(ttl_seconds)
        self.prefix = prefix

    def _key(self, scope, key):
        return f"{self.prefix}{scope}:{key}"

    async def acquire(self, scope, key, digest):
        import json as _json

        rkey = self._key(scope, key)
        record = {"payload_hash": digest, "state": "in_progress"}
        created = await self.client.set(rkey, _json.dumps(record), nx=True, ex=self.ttl_seconds)
        if created:
            return AcquireResult("created")
        raw = await self.client.get(rkey)
        if raw is None:
            return AcquireResult("in_progress")
        data = _json.loads(raw)
        if not hmac.compare_digest(str(data.get("payload_hash") or ""), digest):
            return AcquireResult("conflict")
        if data.get("state") == "completed":
            saved = data["response"]
            response = StoredResponse(
                saved["status_code"],
                bytes.fromhex(saved["body_hex"]),
                saved.get("content_type", "application/json"),
                tuple(tuple(h) for h in saved.get("headers", [])),
            )
            return AcquireResult("replay", response)
        return AcquireResult("in_progress")

    async def complete(self, scope, key, response):
        import json as _json

        current = await self.client.get(self._key(scope, key))
        if current is None:
            return
        data = _json.loads(current)
        data["state"] = "completed"
        data["response"] = {
            "status_code": response.status_code,
            "body_hex": response.body.hex(),
            "content_type": response.content_type,
            "headers": [list(h) for h in response.headers],
        }
        await self.client.set(self._key(scope, key), _json.dumps(data), ex=self.ttl_seconds)

    async def fail(self, scope, key):
        await self.client.delete(self._key(scope, key))
