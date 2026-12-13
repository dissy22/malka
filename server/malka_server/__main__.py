"""Command line entry point: python -m malka_server --library PATH ..."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .app import create_app
from .catalog import Catalog


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="malka_server",
        description="Read-only Malka music streaming server for mobile browsers.",
    )
    parser.add_argument(
        "--library",
        action="append",
        dest="libraries",
        required=True,
        metavar="PATH",
        help="Malka library root (or its .malka directory); may be repeated",
    )
    parser.add_argument("--host", default="0.0.0.0", help="Bind address (default 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8080, help="Port (default 8080)")
    parser.add_argument(
        "--password",
        default=os.environ.get("MALKA_SERVER_PASSWORD"),
        help="Shared password; defaults to MALKA_SERVER_PASSWORD env variable",
    )
    parser.add_argument("--log-level", default="info", help="uvicorn log level")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if not args.password:
        print(
            "A shared password is required: pass --password or set "
            "MALKA_SERVER_PASSWORD.",
            file=sys.stderr,
        )
        return 2
    try:
        catalog = Catalog(args.libraries)
    except ValueError as exc:
        print(f"Library error: {exc}", file=sys.stderr)
        return 2

    for lib in catalog.libraries:
        print(f"Library {lib.index}: {lib.root} -> {lib.db_path}")

    import uvicorn

    app = create_app(catalog, args.password)
    print(f"Malka streaming server: http://{args.host}:{args.port}")
    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        log_level=args.log_level,
        access_log=True,
        # Avoid uvloop/httptools even if they happen to be installed: plain
        # asyncio + h11 is pure Python and reliable on RISC-V.
        loop="asyncio",
        http="h11",
        ws="none",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
