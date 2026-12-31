import hashlib
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.collectors.base import Article
from app.models import Author, Comment, Post, Source, Target


def interval(age: timedelta) -> timedelta:
    for hours, minutes in [(1, 15), (6, 30), (24, 120), (72, 720)]:
        if age < timedelta(hours=hours):
            return timedelta(minutes=minutes)
    return timedelta(days=1)


async def author_id(db: AsyncSession, source: UUID, code: str | None) -> UUID | None:
    if not code:
        return None
    stmt = (
        insert(Author)
        .values(source_id=source, pseudonym=code)
        .on_conflict_do_nothing()
        .returning(Author.id)
    )
    value = await db.scalar(stmt)
    if value is not None:
        return value
    return await db.scalar(
        select(Author.id).where(Author.source_id == source, Author.pseudonym == code)
    )


async def save(
    db: AsyncSession, target: Target, data: Article, now: datetime, dry: bool
) -> tuple[int, int, int]:
    post = await db.scalar(
        select(Post).where(
            Post.source_id == target.source_id, Post.external_id == data.external_id
        )
    )
    digest = hashlib.sha256(data.model_dump_json().encode()).hexdigest()
    fresh = post is None
    changed = post is None or post.content_hash != digest
    if post is None:
        post = Post(
            source_id=target.source_id,
            external_id=data.external_id,
            target_id=target.id,
        )
    if not dry:
        post.last_fetched_at = now
        post.next_fetch_at = now + interval(now - data.published_at)
        post.deletion_pending_at = None
    if not changed:
        return (0, 0, 0)
    if not dry:
        post.author_id = await author_id(db, target.source_id, data.author)
        post.title = data.title
        post.category = data.category
        post.content = data.content
        post.original_url = data.original_url
        post.published_at = data.published_at
        post.content_hash = digest
        post.updated_at = now
        db.add(post)
        await db.flush()
    existing = (
        set()
        if fresh
        else set(
            await db.scalars(
                select(Comment.external_id).where(Comment.post_id == post.id)
            )
        )
    )
    incoming = {c.external_id: c for c in data.comments}
    additions = incoming.keys() - existing
    if not dry:
        removed = existing - incoming.keys()
        if removed:
            await db.execute(
                delete(Comment).where(
                    Comment.post_id == post.id, Comment.external_id.in_(removed)
                )
            )
        cache: dict[str | None, UUID | None] = {}
        for key in additions:
            c = incoming[key]
            if c.author not in cache:
                cache[c.author] = await author_id(db, target.source_id, c.author)
            db.add(
                Comment(
                    post_id=post.id,
                    author_id=cache[c.author],
                    **c.model_dump(exclude={"author"}),
                )
            )
        await db.flush()
    return int(fresh), int(not fresh), len(additions)


async def purge(db: AsyncSession, cutoff: datetime, dry: bool) -> int:
    ptt = select(Source.id).where(Source.code == "ptt")
    condition = (Post.source_id.in_(ptt), Post.published_at < cutoff)
    count = await db.scalar(select(func.count(Post.id)).where(*condition))
    if not dry:
        await db.execute(delete(Post).where(*condition))
        await db.execute(
            delete(Author).where(
                Author.source_id.in_(ptt),
                ~select(Post.id).where(Post.author_id == Author.id).exists(),
                ~select(Comment.id).where(Comment.author_id == Author.id).exists(),
            )
        )
    return count or 0
