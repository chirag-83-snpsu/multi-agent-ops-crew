import os
from collections.abc import AsyncGenerator

import pytest
from langgraph.checkpoint.memory import MemorySaver
from sqlalchemy.ext.asyncio import AsyncSession

# Ensure isolated SQLite test DB and mock LLM mode before importing app settings
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("LLM_MOCK_MODE", "true")
os.environ.setdefault("JWT_CURRENT_SECRET", "test-jwt-secret-key-at-least-32-chars-long")
os.environ.setdefault("WEBHOOK_PAGERDUTY_CURRENT_SECRET", "test-pd-secret")
os.environ.setdefault("WEBHOOK_GITHUB_CURRENT_SECRET", "test-gh-secret")
os.environ.setdefault("WEBHOOK_SLACK_CURRENT_SECRET", "test-slack-secret")

from app.core.config import get_settings  # noqa: E402
from app.core.db import Base, get_engine, get_session_factory, reset_db_engine  # noqa: E402
from app.core.redis_client import InMemoryRedisFallback, set_redis_override  # noqa: E402

_PRE_IMPORT_ENV = dict(os.environ)
from app.orchestrator.nodes import set_schedule_sla_callback  # noqa: E402

# Prevent third-party imports (e.g. litellm's load_dotenv) from leaking local .env into pytest
for _k in list(os.environ.keys()):
    if _k not in _PRE_IMPORT_ENV:
        os.environ.pop(_k, None)


@pytest.fixture(autouse=True)
async def isolated_env() -> AsyncGenerator[None, None]:
    get_settings.cache_clear()
    reset_db_engine()
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    redis_fake = InMemoryRedisFallback()
    set_redis_override(redis_fake)
    set_schedule_sla_callback(None)

    yield

    await engine.dispose()
    reset_db_engine()


@pytest.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    factory = get_session_factory()
    async with factory() as session:
        yield session


@pytest.fixture
def memory_saver() -> MemorySaver:
    return MemorySaver()
