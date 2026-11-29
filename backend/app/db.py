"""Postgres access. Two kinds of transaction:

* service_tx(): the table-owner connection; only backend code with explicit owner filters and the worker use it.
* user_tx(user_id): runs as the `authenticated` role with the user's id in request.jwt.claims, exactly like a
  Supabase client request, so row-level security applies to every read made on behalf of a user.
"""
from __future__ import annotations

import json
from contextlib import contextmanager

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


class Database:
    def __init__(self, url: str, min_size: int = 1, max_size: int = 5, check: bool = False):
        # prepare_threshold=None: compatible with transaction-mode poolers (Supavisor)
        # check=True (worker): test each pooled connection before use, so a connection broken by a network drop is
        # replaced instead of failing the next query
        self.pool = ConnectionPool(url, min_size=min_size, max_size=max_size, open=True,
                                   check=ConnectionPool.check_connection if check else None,
                                   kwargs={"row_factory": dict_row, "prepare_threshold": None, "autocommit": False})

    def close(self):
        self.pool.close()

    @contextmanager
    def service_tx(self):
        with self.pool.connection() as conn, conn.transaction():
            yield conn.cursor()

    @contextmanager
    def user_tx(self, user_id: str):
        with self.pool.connection() as conn, conn.transaction():
            cur = conn.cursor()
            cur.execute("select set_config('request.jwt.claims', %s, true)",
                        (json.dumps({"sub": str(user_id), "role": "authenticated"}),))
            cur.execute("set local role authenticated")
            yield cur
