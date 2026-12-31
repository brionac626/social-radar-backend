import os
from uuid import uuid4

import pytest
from sqlalchemy import func, insert, select
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.db.session import engine_for
from app.models import Source, Target
from app.repositories.health import database_ready
from app.services.seed import seed


@pytest.mark.skipif(
    os.getenv("APP_ENV") != "test", reason="requires isolated PostgreSQL"
)
async def test_db():
    engine = engine_for(Settings())
    try:
        assert await database_ready(engine)
        await seed(engine)
        await seed(engine)
        async with engine.connect() as conn:
            assert await conn.scalar(select(func.count()).select_from(Target)) == 6
            assert await conn.scalar(select(func.count()).select_from(Source)) == 2
        for query in [
            insert(Source).values(code="ptt", name="duplicate"),
            insert(Target).values(source_id=uuid4(), target_type="board", value="none"),
        ]:
            with pytest.raises(IntegrityError):
                async with engine.begin() as conn:
                    await conn.execute(query)
    finally:
        await engine.dispose()
