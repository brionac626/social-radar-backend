from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import UUID

from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.collectors.base import BaseCollector, CollectionError, Reference
from app.core.config import Settings
from app.models import Job, Post, Source, Target
from app.repositories.collection import save


class Report(BaseModel):
    status: str = "PENDING"
    request_count: int = 0
    inserted_count: int = 0
    updated_count: int = 0
    skipped_count: int = 0
    deleted_count: int = 0
    comment_count: int = 0
    error_count: int = 0
    error_code: str | None = None


@asynccontextmanager
async def source_lock(engine: AsyncEngine, source: str) -> AsyncIterator[None]:
    async with engine.connect() as conn, conn.begin():
        if not await conn.scalar(
            text("SELECT pg_try_advisory_xact_lock(hashtext(:key))"),
            {"key": "radar:" + source},
        ):
            raise CollectionError("LOCKED")
        yield


def now() -> datetime:
    return datetime.now(UTC)


class Runner:
    def __init__(
        self, db: AsyncSession, collector: BaseCollector, cfg: Settings, dry: bool
    ):
        self.db = db
        self.collector = collector
        self.cfg = cfg
        self.dry = dry

    async def discover(
        self, t: Target, limit: int, result: Report
    ) -> tuple[dict, dict[str, Reference]]:
        # A checkpoint names the last fully consumed head. Pending work stores paths only.
        state = dict(t.cursor or {})
        refs = {p: Reference(path=p) for p in state.get("pending", [])}
        if refs:
            return state, refs
        for _ in range(self.cfg.ptt_max_index_pages):
            page = await self.collector.fetch_index(t.value, state.get("page"))
            result.skipped_count += page.skipped
            stop = False
            for ref in page.entries:
                if ref.path == state.get("head") and not ref.deleted:
                    stop = True
                    break
                state.setdefault("candidate", ref.path)
                refs[ref.path] = ref
                if not state.get("head") and len(refs) >= min(
                    self.cfg.ptt_initial_post_limit, limit
                ):
                    stop = True
                    break
            state["page"] = None if stop else page.previous
            if not state["page"] or len(refs) >= limit:
                break
        return state, refs

    async def process(
        self, t: Target, ref: Reference, cutoff: datetime
    ) -> tuple[int, int, int, int, int]:
        db = self.db
        async with db.begin():
            post = await db.scalar(
                select(Post).where(
                    Post.source_id == t.source_id,
                    Post.external_id == self.collector.external_id(ref.path),
                )
            )
            if (
                not ref.deleted
                and post
                and post.next_fetch_at
                and post.next_fetch_at > now()
            ):
                return (0, 0, 0, 0, 1)
        if not ref.deleted:
            try:
                raw = await self.collector.fetch_post(ref)
                data = self.collector.normalize(ref, raw)
                if data.published_at < cutoff:
                    return (0, 0, 0, 0, 1)
                async with db.begin():
                    values = await save(db, t, data, now(), self.dry)
                return (*values, 0, int(not any(values)))
            except CollectionError as exc:
                if exc.code != "NOT_FOUND":
                    raise
        if not post:
            return (0, 0, 0, 0, 1)
        async with db.begin():
            if ref.deleted or post.deletion_pending_at:
                if not self.dry:
                    await db.delete(post)
                return (0, 0, 0, 1, 0)
            if not self.dry:
                post.deletion_pending_at = now()
                post.next_fetch_at = now() + timedelta(minutes=5)
        return (0, 0, 0, 0, 1)

    async def run(self, target_id: UUID, limit: int, check: bool = False) -> Report:
        if check and not self.dry:
            raise ValueError("access checks must be read-only")
        if limit < 1 or limit > self.cfg.ptt_max_posts_per_run:
            raise ValueError("invalid limit")
        result = Report(status="RUNNING")
        db = self.db
        start = self.collector.requests
        started = now()
        async with db.begin():
            t = (
                await db.scalars(
                    select(Target)
                    .join(Source)
                    .where(
                        Target.id == target_id,
                        Target.enabled,
                        Source.enabled,
                        Source.code == self.collector.source_code,
                    )
                )
            ).one()
            source_id = t.source_id
            cooldown = await db.scalar(
                select(func.max(Target.next_allowed_at)).where(
                    Target.source_id == source_id
                )
            )
            job = Job(target_id=target_id, status="RUNNING", started_at=started)
            if not self.dry:
                await db.execute(
                    update(Job)
                    .where(Job.target_id == target_id, Job.status == "RUNNING")
                    .values(
                        status="FAILED", error_code="INTERRUPTED", finished_at=started
                    )
                )
                db.add(job)
                t.last_attempt_at = started
        state = None
        pending: list[str] = []
        retry_at = None
        try:
            if cooldown and cooldown > started:
                raise CollectionError("RATE_LIMITED", cooldown)
            await self.collector.validate_access(t.value)
            if check:
                await self.collector.fetch_index(t.value, None)
            else:
                state, refs = await self.discover(t, limit, result)
                pending = list(refs)
                async with db.begin():
                    due = await db.scalars(
                        select(Post.external_id)
                        .where(
                            Post.target_id == target_id, Post.next_fetch_at <= started
                        )
                        .order_by(Post.next_fetch_at)
                        .limit(limit)
                    )
                    paths = list(
                        dict.fromkeys(
                            [
                                *pending,
                                *(self.collector.reference_path(key) for key in due),
                            ]
                        )
                    )[:limit]
                for path in paths:
                    try:
                        added, changed, replies, removed, skipped = await self.process(
                            t,
                            refs.get(path, Reference(path=path)),
                            started - timedelta(days=self.cfg.ptt_retention_days),
                        )
                        result.inserted_count += added
                        result.updated_count += changed
                        result.comment_count += replies
                        result.deleted_count += removed
                        result.skipped_count += skipped
                        if path in pending:
                            pending.remove(path)
                    except CollectionError as exc:
                        if exc.code in {
                            "ACCESS_DENIED",
                            "RATE_LIMITED",
                            "POLICY_UNAVAILABLE",
                        }:
                            raise
                        result.error_count += 1
                        result.error_code = exc.code
            result.status = "PARTIAL" if result.error_count else "SUCCESS"
        except CollectionError as exc:
            result.error_count += 1
            result.error_code = exc.code
            retry_at = exc.retry_at
            result.status = {
                "RATE_LIMITED": "RATE_LIMITED",
                "ACCESS_DENIED": "BLOCKED",
                "POLICY_UNAVAILABLE": "BLOCKED",
            }.get(exc.code, "FAILED")
        except (SQLAlchemyError, ValidationError):
            result.status = "FAILED"
            result.error_count += 1
            result.error_code = "WRITE_OR_VALIDATION_FAILED"
        result.request_count = self.collector.requests - start
        if not self.dry:
            async with db.begin():
                target = await db.get(Target, target_id, populate_existing=True)
                assert target
                if state is not None:
                    state["pending"] = pending
                    if not pending and not state.get("page"):
                        state["head"] = state.pop("candidate", state.get("head"))
                    target.cursor = state
                if result.status == "SUCCESS":
                    target.last_success_at = now()
                if retry_at:
                    target.next_allowed_at = retry_at
                await db.execute(
                    update(Job)
                    .where(Job.target_id == target_id, Job.started_at == started)
                    .values(
                        **result.model_dump(),
                        finished_at=now(),
                        collected_count=result.inserted_count + result.updated_count,
                        error_message=result.error_code,
                    )
                )
        return result
