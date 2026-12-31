from alembic import op

revision = "0001"
down_revision = None


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("""CREATE TABLE sources (
	code VARCHAR NOT NULL,
	name VARCHAR NOT NULL,
	enabled BOOLEAN NOT NULL,
	id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (code)
)""")
    op.execute("""CREATE TABLE authors (
	source_id UUID NOT NULL,
	pseudonym VARCHAR NOT NULL,
	id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (source_id, pseudonym),
	FOREIGN KEY(source_id) REFERENCES sources (id) ON DELETE CASCADE
)""")
    op.execute("""CREATE TABLE monitor_targets (
	source_id UUID NOT NULL,
	target_type VARCHAR NOT NULL,
	value VARCHAR NOT NULL,
	enabled BOOLEAN NOT NULL,
	id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (source_id, target_type, value),
	FOREIGN KEY(source_id) REFERENCES sources (id) ON DELETE CASCADE
)""")
    op.execute("""CREATE TABLE collection_jobs (
	target_id UUID NOT NULL,
	status VARCHAR NOT NULL,
	started_at TIMESTAMP WITH TIME ZONE NOT NULL,
	finished_at TIMESTAMP WITH TIME ZONE,
	collected_count INTEGER NOT NULL,
	id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(target_id) REFERENCES monitor_targets (id) ON DELETE CASCADE
)""")
    op.execute(
        """CREATE INDEX ix_collection_jobs_target_id ON collection_jobs (target_id)"""
    )
    op.execute("""CREATE INDEX ix_collection_jobs_status ON collection_jobs (status)""")
    op.execute("""CREATE TABLE posts (
	source_id UUID NOT NULL,
	author_id UUID,
	external_id VARCHAR NOT NULL,
	title VARCHAR,
	content VARCHAR NOT NULL,
	original_url VARCHAR NOT NULL,
	published_at TIMESTAMP WITH TIME ZONE NOT NULL,
	id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (source_id, external_id),
	FOREIGN KEY(source_id) REFERENCES sources (id) ON DELETE CASCADE,
	FOREIGN KEY(author_id) REFERENCES authors (id) ON DELETE SET NULL
)""")
    op.execute("""CREATE INDEX ix_source_time ON posts (source_id, published_at)""")
    op.execute("""CREATE INDEX ix_posts_published_at ON posts (published_at)""")
    op.execute("""CREATE TABLE comments (
	post_id UUID NOT NULL,
	author_id UUID,
	external_id VARCHAR NOT NULL,
	interaction_type VARCHAR NOT NULL,
	content VARCHAR NOT NULL,
	published_at TIMESTAMP WITH TIME ZONE NOT NULL,
	id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (post_id, external_id),
	FOREIGN KEY(post_id) REFERENCES posts (id) ON DELETE CASCADE,
	FOREIGN KEY(author_id) REFERENCES authors (id) ON DELETE SET NULL
)""")
    op.execute("""CREATE INDEX ix_comments_published_at ON comments (published_at)""")


def downgrade():
    op.drop_table("comments")
    op.drop_table("posts")
    op.drop_table("collection_jobs")
    op.drop_table("monitor_targets")
    op.drop_table("authors")
    op.drop_table("sources")
