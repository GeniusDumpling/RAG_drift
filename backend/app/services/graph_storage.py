"""Common Neo4j connection and explicit transactions for source-specific graph stores."""

import threading
from contextlib import contextmanager
from typing import Any

from neo4j import GraphDatabase
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from app.core.config import Settings

_REAL_DRIVER_FACTORY = GraphDatabase.driver
_POOL_LOCK = threading.Lock()
_DRIVER_POOL: dict[tuple[str, str, str], Any] = {}
_SYNC_ENGINE_POOL: dict[str, Engine] = {}


def get_shared_sync_engine(url: str) -> Engine:
    with _POOL_LOCK:
        engine = _SYNC_ENGINE_POOL.get(url)
        if engine is None:
            engine = create_engine(
                url,
                pool_pre_ping=True,
                pool_size=5,
                max_overflow=10,
            )
            _SYNC_ENGINE_POOL[url] = engine
        return engine


def close_shared_graph_resources() -> None:
    with _POOL_LOCK:
        drivers = list(_DRIVER_POOL.values())
        _DRIVER_POOL.clear()
        engines = list(_SYNC_ENGINE_POOL.values())
        _SYNC_ENGINE_POOL.clear()
    for driver in drivers:
        try:
            driver.close()
        except Exception:
            pass
    for engine in engines:
        try:
            engine.dispose()
        except Exception:
            pass
    try:
        from app.services.video_graph.storage import clear_ready_cache

        clear_ready_cache()
    except Exception:
        pass


class Neo4jStore:
    def __init__(self, settings: Settings, *, config_prefix: str = "neo4j"):
        self.settings = settings
        uri = getattr(settings, f"{config_prefix}_uri", None)
        password = getattr(settings, f"{config_prefix}_password", None)
        if not uri:
            raise ValueError(f"请配置 {config_prefix.upper()}_URI")
        if not password:
            raise ValueError(f"请配置 {config_prefix.upper()}_PASSWORD")
        user = getattr(settings, f"{config_prefix}_user")
        if GraphDatabase.driver is _REAL_DRIVER_FACTORY:
            key = (uri, user, password)
            with _POOL_LOCK:
                driver = _DRIVER_POOL.get(key)
                if driver is None:
                    driver = GraphDatabase.driver(
                        uri,
                        auth=(user, password),
                        connection_timeout=10,
                        max_transaction_retry_time=15,
                    )
                    _DRIVER_POOL[key] = driver
            self.driver = driver
            self._pooled = True
        else:
            self.driver = GraphDatabase.driver(
                uri,
                auth=(user, password),
                connection_timeout=10,
                max_transaction_retry_time=15,
            )
            self._pooled = False
        self.database = getattr(settings, f"{config_prefix}_database")

    def close(self):
        if not getattr(self, "_pooled", False):
            self.driver.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    @contextmanager
    def transaction(self):
        with self.driver.session(database=self.database) as session:
            with session.begin_transaction(timeout=120) as tx:
                yield tx
                tx.commit()

    def read(self, cypher, **params):
        with self.driver.session(database=self.database) as session:
            return session.execute_read(lambda tx: tx.run(cypher, parameters=params).data())
