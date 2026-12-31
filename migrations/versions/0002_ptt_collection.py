import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0002_ptt_collection"
down_revision = "0001"


def upgrade():
    op.add_column(
        "monitor_targets", sa.Column("last_success_at", sa.DateTime(timezone=True))
    )
    op.add_column(
        "monitor_targets", sa.Column("last_attempt_at", sa.DateTime(timezone=True))
    )
    op.add_column(
        "monitor_targets", sa.Column("next_allowed_at", sa.DateTime(timezone=True))
    )
    op.add_column("monitor_targets", sa.Column("cursor", JSONB))
    op.add_column(
        "collection_jobs",
        sa.Column("trigger_type", sa.String, server_default="manual", nullable=False),
    )
    op.add_column(
        "collection_jobs",
        sa.Column("request_count", sa.Integer, server_default="0", nullable=False),
    )
    op.add_column(
        "collection_jobs",
        sa.Column("inserted_count", sa.Integer, server_default="0", nullable=False),
    )
    op.add_column(
        "collection_jobs",
        sa.Column("updated_count", sa.Integer, server_default="0", nullable=False),
    )
    op.add_column(
        "collection_jobs",
        sa.Column("comment_count", sa.Integer, server_default="0", nullable=False),
    )
    op.add_column(
        "collection_jobs",
        sa.Column("skipped_count", sa.Integer, server_default="0", nullable=False),
    )
    op.add_column(
        "collection_jobs",
        sa.Column("deleted_count", sa.Integer, server_default="0", nullable=False),
    )
    op.add_column(
        "collection_jobs",
        sa.Column("error_count", sa.Integer, server_default="0", nullable=False),
    )
    op.add_column("collection_jobs", sa.Column("error_code", sa.String))
    op.add_column("collection_jobs", sa.Column("error_message", sa.String))
    op.add_column(
        "posts",
        sa.Column(
            "target_id",
            sa.Uuid,
            sa.ForeignKey("monitor_targets.id", ondelete="SET NULL"),
        ),
    )
    op.add_column("posts", sa.Column("category", sa.String))
    op.add_column("posts", sa.Column("content_hash", sa.String))
    op.add_column("posts", sa.Column("last_fetched_at", sa.DateTime(timezone=True)))
    op.add_column("posts", sa.Column("next_fetch_at", sa.DateTime(timezone=True)))
    op.add_column("posts", sa.Column("updated_at", sa.DateTime(timezone=True)))
    op.add_column("posts", sa.Column("deletion_pending_at", sa.DateTime(timezone=True)))
    op.create_index("ix_target_fetch", "posts", ["target_id", "next_fetch_at"])


def downgrade():
    op.drop_index("ix_target_fetch", table_name="posts")
    op.drop_column("posts", "deletion_pending_at")
    op.drop_column("posts", "updated_at")
    op.drop_column("posts", "next_fetch_at")
    op.drop_column("posts", "last_fetched_at")
    op.drop_column("posts", "content_hash")
    op.drop_column("posts", "category")
    op.drop_column("posts", "target_id")
    op.drop_column("collection_jobs", "error_message")
    op.drop_column("collection_jobs", "error_code")
    op.drop_column("collection_jobs", "error_count")
    op.drop_column("collection_jobs", "deleted_count")
    op.drop_column("collection_jobs", "skipped_count")
    op.drop_column("collection_jobs", "comment_count")
    op.drop_column("collection_jobs", "updated_count")
    op.drop_column("collection_jobs", "inserted_count")
    op.drop_column("collection_jobs", "request_count")
    op.drop_column("collection_jobs", "trigger_type")
    op.drop_column("monitor_targets", "cursor")
    op.drop_column("monitor_targets", "next_allowed_at")
    op.drop_column("monitor_targets", "last_attempt_at")
    op.drop_column("monitor_targets", "last_success_at")
