# py-idempotency-kit

FastAPI middleware enforcing `Idempotency-Key` headers with canonical payload hashing, atomic in-memory locks, and an optional Redis-backed store.

Built in Python for FastAPI and modern backend engineering—production-ready, async-friendly, and tested offline without external services.

## Problem

Retried POSTs can create duplicate payments or jobs. This package makes mutating requests safely repeatable: the first key executes once, identical retries replay the stored response, and a reused key with a different payload returns 409.

## Quickstart

1. Install:

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

2. Run the demo API:

```bash
py-idempotency-kit --host 127.0.0.1 --port 8080
```

3. Send the same keyed request twice:

```bash
curl -s localhost:8080/payments -H 'Idempotency-Key: pay-1' -H 'Content-Type: application/json' -d '{"amount": 10}'
curl -s localhost:8080/payments -H 'Idempotency-Key: pay-1' -H 'Content-Type: application/json' -d '{"amount": 10}'
```

## Architecture

`MemoryIdempotencyStore` holds TTL-bound records behind an asyncio lock. `RedisIdempotencyStore` uses `SET NX` with the same semantics for multi-process deployments. Middleware scopes keys by method, path, and `x-api-key`/`x-user-id` principal, stores only sub-500 responses, and releases failed requests for retry.

## Usage

```python
from fastapi import FastAPI
from py_idempotency_kit import IdempotencyMiddleware

app = FastAPI()
app.add_middleware(IdempotencyMiddleware)
```

CLI flags: `--host`, `--port`, and `--ttl-seconds`. Replay responses carry `Idempotency-Replayed: true`; first executions carry `false`.

## License

Apache-2.0. See [LICENSE](LICENSE).
