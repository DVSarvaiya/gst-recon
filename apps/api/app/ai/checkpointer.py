from langgraph.checkpoint.memory import MemorySaver

from app.core.config import get_settings

_memory_saver = MemorySaver()


def get_checkpointer():
    """Return PostgresSaver in production and MemorySaver in development/testing."""
    settings = get_settings()
    if settings.ENVIRONMENT.lower() == "production" and settings.SYNC_DATABASE_URL:
        try:
            from langgraph.checkpoint.postgres import PostgresSaver

            return PostgresSaver.from_conn_string(settings.SYNC_DATABASE_URL)
        except Exception:
            return _memory_saver
    return _memory_saver
