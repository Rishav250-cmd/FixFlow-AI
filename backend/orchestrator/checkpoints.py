"""Keeps every graph run in PostgreSQL, so a run that waits for an admin survives a restart.

The tables are made by LangGraph and have their own schema, apart from the tables in docs/database.sql.
"""

import os
import threading
from contextlib import asynccontextmanager

import psycopg
from fastapi.concurrency import run_in_threadpool
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row

from mcp_servers.complaint.store import ServiceUnavailable


SCHEMA = "langgraph"
ready = set()  # the databases that already have the tables
one_at_a_time = threading.Lock()


class ThreadSaver(PostgresSaver):
    """LangGraph's saver, used from async code through a thread.

    The async saver of the package does not work with the default event loop on Windows.
    """

    async def aget_tuple(self, config):
        return await run_in_threadpool(self.get_tuple, config)

    async def alist(self, config, **options):
        for item in await run_in_threadpool(lambda: list(self.list(config, **options))):
            yield item

    async def aput(self, *values):
        return await run_in_threadpool(self.put, *values)

    async def aput_writes(self, *values):
        return await run_in_threadpool(self.put_writes, *values)


def connect():
    url = os.environ["DATABASE_URL"]
    db = psycopg.connect(url, autocommit=True, row_factory=dict_row, prepare_threshold=None, connect_timeout=5)
    try:
        saver = ThreadSaver(db)
        with one_at_a_time:
            if url not in ready:
                db.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
            db.execute(f"SET search_path TO {SCHEMA}")
            if url not in ready:
                saver.setup()
                ready.add(url)
        return saver
    except BaseException:
        db.close()
        raise


@asynccontextmanager
async def open_saver():
    """One connection for one run. A run that waits for an admin keeps no connection open."""
    try:
        saver = await run_in_threadpool(connect)
        try:
            yield saver
        finally:
            saver.conn.close()
    except psycopg.OperationalError as error:
        raise ServiceUnavailable("database") from error
