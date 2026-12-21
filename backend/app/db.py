"""Postgres connections. Each repository call opens a short autocommit
connection; LangGraph's PostgresSaver manages its own from the same URL."""

from __future__ import annotations

import psycopg


def connect(database_url: str) -> psycopg.Connection:
    return psycopg.connect(database_url, autocommit=True)
