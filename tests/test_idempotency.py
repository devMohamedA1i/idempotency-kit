import asyncio

from fastapi.testclient import TestClient

from py_idempotency_kit import (
    MemoryIdempotencyStore,
    RedisIdempotencyStore,
    StoredResponse,
    create_demo_app,
    payload_hash,
)
from py_idempotency_kit.cli import build_parser


def test_payload_hash_stable():
    assert payload_hash({"b": 1, "a": 2}) == payload_hash({"a": 2, "b": 1})


def test_store_replay_conflict_and_expiry():
    async def scenario():
        clock = {"now": 100.0}
        store = MemoryIdempotencyStore(ttl_seconds=10, clock=lambda: clock["now"])
        assert (await store.acquire("POST:/x", "k", "h1")).status == "created"
        assert (await store.acquire("POST:/x", "k", "h1")).status == "in_progress"
        assert (await store.acquire("POST:/x", "k", "h2")).status == "conflict"
        await store.complete("POST:/x", "k", StoredResponse(201, b"{}"))
        replay = await store.acquire("POST:/x", "k", "h1")
        assert replay.status == "replay" and replay.response.status_code == 201
        clock["now"] += 11
        assert (await store.acquire("POST:/x", "k", "h9")).status == "created"

    asyncio.run(scenario())


def test_middleware_replays_without_reexecuting():
    app = create_demo_app()
    with TestClient(app) as client:
        headers = {"Idempotency-Key": "pay-1"}
        first = client.post("/payments", json={"amount": 10}, headers=headers)
        second = client.post("/payments", json={"amount": 10}, headers=headers)
        assert first.status_code == 200
        assert second.headers["Idempotency-Replayed"] == "true"
        assert first.json()["id"] == second.json()["id"] == 1


def test_middleware_conflict_and_missing_key():
    app = create_demo_app()
    with TestClient(app) as client:
        headers = {"Idempotency-Key": "pay-2"}
        client.post("/payments", json={"amount": 1}, headers=headers)
        conflict = client.post("/payments", json={"amount": 2}, headers=headers)
        assert conflict.status_code == 409
        assert client.post("/payments", json={"amount": 3}).status_code == 200


class FakeRedis:
    def __init__(self):
        self.data = {}

    async def set(self, key, value, nx=False, ex=None):
        if nx and key in self.data:
            return None
        self.data[key] = value
        return True

    async def get(self, key):
        return self.data.get(key)

    async def delete(self, key):
        self.data.pop(key, None)
        return 1


def test_redis_store_fake_client():
    async def scenario():
        store = RedisIdempotencyStore(FakeRedis())
        assert (await store.acquire("s", "k", "h")).status == "created"
        await store.complete("s", "k", StoredResponse(200, b'{"ok":true}'))
        replay = await store.acquire("s", "k", "h")
        assert replay.status == "replay"
        assert replay.response.body == b'{"ok":true}'

    asyncio.run(scenario())


def test_cli_parser_defaults():
    args = build_parser().parse_args([])
    assert args.port == 8080
