import asyncio

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.db.session import engine_for
from app.models import Source, Target

BOARDS = ["Gossiping", "HatePolitics", "Stock", "Tech_Job", "Lifeismoney", "C_Chat"]


async def seed(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        for code, name in [("ptt", "PTT"), ("threads", "Threads")]:
            await conn.execute(
                insert(Source).values(code=code, name=name).on_conflict_do_nothing()
            )
        ptt = await conn.scalar(select(Source.id).where(Source.code == "ptt"))
        for board in BOARDS:
            await conn.execute(
                insert(Target)
                .values(source_id=ptt, target_type="board", value=board)
                .on_conflict_do_nothing()
            )


async def main() -> None:
    engine = engine_for(Settings())
    try:
        await seed(engine)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
