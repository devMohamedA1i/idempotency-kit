from fastapi import FastAPI
from fastapi.testclient import TestClient

from py_idempotency_kit.core import MemoryIdempotencyStore
from py_idempotency_kit.middleware import IdempotencyMiddleware


def test_raw_body_conflict_detection_and_hashed_principal_scope():
    store = MemoryIdempotencyStore()
    app = FastAPI()
    app.add_middleware(IdempotencyMiddleware, store=store)

    @app.post("/raw")
    async def raw_ep():
        return {"ok": True}

    client = TestClient(app)
    r1 = client.post(
        "/raw", content=b"amount=10", headers={"Idempotency-Key": "k1", "x-api-key": "secret-tok"}
    )
    r2 = client.post(
        "/raw", content=b"amount=99", headers={"Idempotency-Key": "k1", "x-api-key": "secret-tok"}
    )
    assert r1.status_code == 200
    assert r2.status_code == 409
    assert all("secret-tok" not in scope for scope, _ in store._records)
