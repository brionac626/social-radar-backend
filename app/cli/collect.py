import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from datetime import timedelta
from secrets import token_bytes
from typing import Literal

import httpx
import typer
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.collectors.base import CollectionError
from app.collectors.ptt.client import PttCollector
from app.collectors.runner import Runner, now, source_lock
from app.core.config import Settings
from app.db.session import engine_for
from app.models import Comment, Job, Post, Source, Target
from app.repositories.collection import purge

cli = typer.Typer(pretty_exceptions_enable=False)
collect = typer.Typer()
targets = typer.Typer()
jobs = typer.Typer()
retention = typer.Typer()
for name, group in [
    ("targets", targets),
    ("jobs", jobs),
    ("collect", collect),
    ("retention", retention),
]:
    cli.add_typer(group, name=name)


def output(data: dict) -> None:
    typer.echo(json.dumps(data, ensure_ascii=False, default=str))


def execute(action: Callable[[Settings, AsyncSession], Awaitable[None]]) -> None:
    async def run() -> None:
        cfg = Settings()
        engine = engine_for(cfg)
        try:
            async with AsyncSession(engine, expire_on_commit=False) as db:
                await action(cfg, db)
        finally:
            await engine.dispose()

    try:
        asyncio.run(run())
    except CollectionError as exc:
        raise typer.BadParameter(exc.code) from None
    except ValidationError:
        raise typer.BadParameter("請確認環境設定與資料庫密碼") from None
    except typer.Exit:
        raise
    except Exception as exc:  # noqa: BLE001 - report class only, never SQL or document text
        typer.echo(f"執行失敗 ({type(exc).__name__})", err=True)
        raise typer.Exit(1) from None


def bound_engine(db: AsyncSession) -> AsyncEngine:
    assert isinstance(db.bind, AsyncEngine)
    return db.bind


def boards():
    return (
        select(Target)
        .join(Source)
        .where(Source.code == "ptt", Target.target_type == "board")
        .order_by(Target.value)
    )


@targets.command("list")
def list_targets() -> None:
    async def show(cfg: Settings, db: AsyncSession) -> None:
        for t in await db.scalars(boards()):
            output(
                {
                    "board": t.value,
                    "enabled": t.enabled,
                    "last_success": t.last_success_at,
                    "next_allowed": t.next_allowed_at,
                }
            )

    execute(show)


@targets.command("set")
def set_board(
    board: str, enabled: bool = typer.Option(..., "--enable/--disable")
) -> None:
    async def change(cfg: Settings, db: AsyncSession) -> None:
        async with source_lock(bound_engine(db), "ptt"), db.begin():
            src = (await db.scalars(select(Source).where(Source.code == "ptt"))).one()
            t = await db.scalar(boards().where(Target.value == board))
            if not t:
                raise CollectionError("UNKNOWN_BOARD")
            t.enabled = enabled
            await db.flush()
            src.enabled = bool(await db.scalar(boards().where(Target.enabled)))
        output({"board": board, "enabled": enabled})

    execute(change)


@collect.command("ptt")
def collect_ptt(
    board: str | None = typer.Option(None),
    all_boards: bool = typer.Option(False, "--all"),
    limit: int | None = typer.Option(None, min=1, max=30),
    dry_run: bool = False,
    check_access: bool = False,
) -> None:
    if board and all_boards or not (board or all_boards or check_access):
        raise typer.BadParameter("請指定 --board 或 --all")

    async def run(cfg: Settings, db: AsyncSession) -> None:
        dry = dry_run or check_access
        secret = cfg.author_pseudonym_secret.get_secret_value().encode()
        if not cfg.ptt_enabled:
            raise CollectionError("PTT_DISABLED")
        if not dry and len(secret) < 32:
            raise CollectionError("SECRET_REQUIRED")
        async with (
            source_lock(bound_engine(db), "ptt"),
            httpx.AsyncClient(trust_env=False) as http,
        ):
            async with db.begin():
                query = boards().where(Source.enabled, Target.enabled)
                if board:
                    query = query.where(Target.value == board)
                selected = [(t.id, t.value) for t in await db.scalars(query)]
                if not selected:
                    raise CollectionError("NO_ENABLED_TARGET")
                if not dry:
                    await purge(
                        db, now() - timedelta(days=cfg.ptt_retention_days), False
                    )
            runner = Runner(
                db, PttCollector(cfg, http, secret or token_bytes(32)), cfg, dry
            )
            failed = False
            for key, name in selected:
                start = time.monotonic()
                report = await runner.run(
                    key, min(limit or 30, cfg.ptt_max_posts_per_run), check_access
                )
                output(
                    {
                        "board": name,
                        "dry_run": dry,
                        "duration": round(time.monotonic() - start, 2),
                        **report.model_dump(),
                    }
                )
                failed |= report.status != "SUCCESS"
                if report.status in ("RATE_LIMITED", "BLOCKED"):
                    break
            if not dry:
                async with db.begin():
                    await purge(
                        db, now() - timedelta(days=cfg.ptt_retention_days), False
                    )
            if failed:
                raise typer.Exit(1)

    execute(run)


@jobs.command("list")
def recent(source: Literal["ptt"] = "ptt") -> None:
    async def show(cfg: Settings, db: AsyncSession) -> None:
        for job, name in await db.execute(
            select(Job, Target.value)
            .join(Target)
            .join(Source)
            .where(Source.code == source)
            .order_by(Job.started_at.desc())
            .limit(20)
        ):
            output(
                {
                    "board": name,
                    "status": job.status,
                    "started": job.started_at,
                    "requests": job.request_count,
                    "added": job.inserted_count,
                    "updated": job.updated_count,
                    "comments": job.comment_count,
                    "error": job.error_code,
                }
            )

    execute(show)


@cli.command()
def stats(source: Literal["ptt"] = "ptt") -> None:
    async def show(cfg: Settings, db: AsyncSession) -> None:
        posts = select(Post.id).join(Source).where(Source.code == source)
        output(
            {
                "source": source,
                "posts": await db.scalar(
                    select(func.count()).select_from(posts.subquery())
                ),
                "comments": await db.scalar(
                    select(func.count(Comment.id)).where(Comment.post_id.in_(posts))
                ),
            }
        )

    execute(show)


@retention.command()
def cleanup(dry_run: bool = False) -> None:
    async def clean(cfg: Settings, db: AsyncSession) -> None:
        async with source_lock(bound_engine(db), "ptt"), db.begin():
            count = await purge(
                db, now() - timedelta(days=cfg.ptt_retention_days), dry_run
            )
        output({"expired_posts": count, "dry_run": dry_run})

    execute(clean)


if __name__ == "__main__":
    cli()
