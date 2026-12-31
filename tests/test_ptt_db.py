import asyncio
import os
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.collectors.base import CollectionError
from app.collectors.ptt.client import PttCollector
from app.collectors.ptt.parser import TZ
from app.collectors.runner import Runner, now, source_lock
from app.core.config import Settings
from app.db.session import engine_for
from app.models import Comment, Job, Post, Source, Target
from app.repositories.collection import purge
from app.services.seed import seed


@pytest.mark.skipif(
    os.getenv("APP_ENV") != "test", reason="requires isolated PostgreSQL"
)
async def test_ingest(monkeypatch):
    cfg = Settings(ptt_enabled=True)
    engine = engine_for(cfg)
    await seed(engine)
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    index = "".join(
        f'<div class="r-ent"><div class="title"><a href="/bbs/Stock/M.{i}.A.A00.html">測試</a></div></div>'
        for i in range(1, 11)
    )
    html = (Path(__file__).parent / "fixtures/ptt/article.html").read_text()
    stamp = (now() - timedelta(minutes=30)).astimezone(TZ)
    html = html.replace(
        "Tue Dec 31 23:30:00 2024", stamp.strftime("%a %b %d %H:%M:%S %Y")
    )
    for i in range(1, 4):
        html = html.replace(
            f"01/01 00:0{i}", (stamp + timedelta(minutes=i)).strftime("%m/%d %H:%M")
        )
    status = 200

    def respond(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        if req.url.path.endswith("index.html"):
            return httpx.Response(
                200, text=f'<div class="r-list-container">{index}</div>'
            )
        return httpx.Response(status, text=html)

    async with source_lock(engine, "ptt"):
        with pytest.raises(CollectionError, match="LOCKED"):
            async with source_lock(engine, "ptt"):
                pass
    async with (
        engine.connect() as conn,
        conn.begin(),
        AsyncSession(
            conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
        ) as db,
        httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client,
    ):
        async with db.begin():
            await db.execute(
                update(Source).where(Source.code == "ptt").values(enabled=True)
            )
            target = await db.scalar(select(Target).where(Target.value == "Stock"))
            target.enabled = True
            tid = target.id
        collector = PttCollector(cfg, client, b"test")
        runner = Runner(db, collector, cfg, False)

        async def count(cls):
            async with db.begin():
                return await db.scalar(select(func.count(cls.id)))

        async def due():
            async with db.begin():
                await db.execute(
                    update(Post)
                    .where(Post.external_id == "Stock/M.1.A.A00")
                    .values(next_fetch_at=stamp)
                )

        assert (
            await Runner(db, collector, cfg, True).run(tid, 10)
        ).inserted_count == 10
        assert await count(Job) == await count(Post) == 0
        result = await runner.run(tid, 10)
        assert result.inserted_count == 10 and result.comment_count == 30
        assert (await runner.run(tid, 10)).inserted_count == 0
        push = html[html.index('<div class="push"') :].split("</div>")[0] + "</div>"
        html = html.replace("測試🙂", "新版🙂").replace(push, push * 6)
        await due()
        report = await runner.run(tid, 10)
        assert report.updated_count == 1 and report.comment_count == 5
        assert await count(Comment) == 35
        await due()
        assert (await runner.run(tid, 10)).comment_count == 0
        original = html
        html = "<div>broken</div>"
        await due()
        assert (await runner.run(tid, 10)).status == "PARTIAL"
        assert await count(Comment) == 35
        html = original

        async def failing(*args):
            await db.execute(update(Post).values(title="rollback"))
            raise IntegrityError("test", {}, Exception())

        with monkeypatch.context() as m:
            m.setattr("app.collectors.runner.save", failing)
            assert (await runner.run(tid, 10)).status == "FAILED"
        async with db.begin():
            assert not await db.scalar(select(Post).where(Post.title == "rollback"))
        status = 404
        assert (await runner.run(tid, 10)).deleted_count == 0
        await due()
        assert (await runner.run(tid, 10)).deleted_count == 1
        assert await count(Post) == 9 and await count(Comment) == 27
        async with db.begin():
            assert await purge(db, now(), True) == 9
            assert await purge(db, now(), False) == 9
        assert await count(Comment) == 0
        await conn.rollback()
    await engine.dispose()
