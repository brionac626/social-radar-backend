from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.models import Base


async def database_ready(engine: AsyncEngine) -> bool:
    async with engine.connect() as conn:
        result = await conn.scalar(
            text("""SELECT EXISTS(SELECT FROM pg_extension WHERE extname='vector')
 AND NOT EXISTS(SELECT FROM unnest(CAST(:tables AS text[])) AS t(name)
 WHERE to_regclass('public.' || name) IS NULL)"""),
            {"tables": list(Base.metadata.tables)},
        )
        return bool(result)
