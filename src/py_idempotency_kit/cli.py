"""CLI for py-idempotency-kit."""

from __future__ import annotations

import argparse

import uvicorn

from . import __version__
from .middleware import create_demo_app


def build_parser():
    p = argparse.ArgumentParser(
        prog="py-idempotency-kit",
        description="Run a demo API protected by Idempotency-Key middleware.",
    )
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--ttl-seconds", type=float, default=3600.0)
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def main(argv=None):
    from .core import MemoryIdempotencyStore

    args = build_parser().parse_args(argv)
    app = create_demo_app(MemoryIdempotencyStore(args.ttl_seconds))
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
