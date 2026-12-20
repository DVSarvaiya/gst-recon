import logging
from typing import Optional

from langgraph.checkpoint.memory import MemorySaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.core.config import get_settings

logger = logging.getLogger(__name__)

_pool: Optional[ConnectionPool] = None
_postgres_saver = None
_memory_saver = MemorySaver()


def _to_psycopg_dsn(dsn: str) -> str:
    return dsn.replace("postgresql+psycopg://", "postgresql://", 1).replace(
        "postgresql+asyncpg://", "postgresql://", 1
    )


def init_postgres_checkpointer(conn_string: Optional[str] = None):
    """Create a ConnectionPool, build PostgresSaver(pool), and call setup() once."""
    global _pool, _postgres_saver
    from langgraph.checkpoint.postgres import PostgresSaver
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

    dsn = _to_psycopg_dsn(conn_string or get_settings().SYNC_DATABASE_URL)
    if _pool is not None:
        try:
            _pool.close()
        except Exception:
            logger.warning("Error closing existing PostgresSaver pool", exc_info=True)

    _pool = ConnectionPool(
        conninfo=dsn,
        max_size=10,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        open=True,
    )
    serde = JsonPlusSerializer(
        allowed_msgpack_modules=[
            ("app.ai.schemas", "RootCause"),
            ("app.ai.schemas", "Diagnosis"),
            ("app.ai.schemas", "CitedPassage"),
            ("app.ai.schemas", "EmailDraft"),
        ]
    )
    saver = PostgresSaver(_pool, serde=serde)
    saver.setup()
    _postgres_saver = saver
    return saver


def close_postgres_checkpointer() -> None:
    """Close the shared ConnectionPool cleanly on application shutdown."""
    global _pool, _postgres_saver
    if _pool is not None:
        try:
            _pool.close()
        except Exception:
            logger.warning("Error closing PostgresSaver pool", exc_info=True)
        _pool = None
    _postgres_saver = None


def get_checkpointer():
    """Return initialized PostgresSaver; use MemorySaver only inside unit tests."""
    if _postgres_saver is not None:
        return _postgres_saver
    settings = get_settings()
    if settings.ENVIRONMENT.lower() == "test":
        return _memory_saver
    return init_postgres_checkpointer(settings.SYNC_DATABASE_URL)
