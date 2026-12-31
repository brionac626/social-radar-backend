from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Index, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Source(Base):
    __tablename__ = "sources"
    code: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    enabled: Mapped[bool] = mapped_column(default=False)


class Target(Base):
    __tablename__ = "monitor_targets"
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_allowed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cursor: Mapped[dict | None] = mapped_column(JSONB)
    __table_args__ = (UniqueConstraint("source_id", "target_type", "value"),)
    source_id: Mapped[UUID] = mapped_column(
        ForeignKey("sources.id", ondelete="CASCADE")
    )
    target_type: Mapped[str]
    value: Mapped[str]
    enabled: Mapped[bool] = mapped_column(default=False)


class Job(Base):
    __tablename__ = "collection_jobs"
    trigger_type: Mapped[str] = mapped_column(server_default="manual", nullable=False)
    request_count: Mapped[int] = mapped_column(server_default="0", nullable=False)
    inserted_count: Mapped[int] = mapped_column(server_default="0", nullable=False)
    updated_count: Mapped[int] = mapped_column(server_default="0", nullable=False)
    comment_count: Mapped[int] = mapped_column(server_default="0", nullable=False)
    skipped_count: Mapped[int] = mapped_column(server_default="0", nullable=False)
    deleted_count: Mapped[int] = mapped_column(server_default="0", nullable=False)
    error_count: Mapped[int] = mapped_column(server_default="0", nullable=False)
    error_code: Mapped[str | None] = mapped_column()
    error_message: Mapped[str | None] = mapped_column()
    target_id: Mapped[UUID] = mapped_column(
        ForeignKey("monitor_targets.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[str] = mapped_column(index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    collected_count: Mapped[int] = mapped_column(default=0)


class Author(Base):
    __tablename__ = "authors"
    __table_args__ = (UniqueConstraint("source_id", "pseudonym"),)
    source_id: Mapped[UUID] = mapped_column(
        ForeignKey("sources.id", ondelete="CASCADE")
    )
    pseudonym: Mapped[str]


class Post(Base):
    __tablename__ = "posts"
    target_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("monitor_targets.id", ondelete="SET NULL")
    )
    category: Mapped[str | None] = mapped_column()
    content_hash: Mapped[str | None] = mapped_column()
    last_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_fetch_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deletion_pending_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    __table_args__ = (
        UniqueConstraint("source_id", "external_id"),
        Index("ix_target_fetch", "target_id", "next_fetch_at"),
        Index("ix_source_time", "source_id", "published_at"),
    )
    source_id: Mapped[UUID] = mapped_column(
        ForeignKey("sources.id", ondelete="CASCADE")
    )
    author_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("authors.id", ondelete="SET NULL")
    )
    external_id: Mapped[str]
    title: Mapped[str | None]
    content: Mapped[str]
    original_url: Mapped[str]
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class Comment(Base):
    __tablename__ = "comments"
    __table_args__ = (UniqueConstraint("post_id", "external_id"),)
    post_id: Mapped[UUID] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"))
    author_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("authors.id", ondelete="SET NULL")
    )
    external_id: Mapped[str]
    interaction_type: Mapped[str]
    content: Mapped[str]
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
