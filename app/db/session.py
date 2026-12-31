from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.core.config import Settings


def engine_for(settings: Settings) -> AsyncEngine:
    return create_async_engine(
        settings.url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
        pool_timeout=1,
        hide_parameters=True,
        connect_args={"timeout": 2},
    )
