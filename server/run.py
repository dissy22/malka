#!/usr/bin/env python3
"""Convenience launcher: python server/run.py --library /path."""

from malka_server.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
