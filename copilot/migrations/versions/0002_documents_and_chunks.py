"""Documents and their chunks, with the embedding column sized by EMBED_DIM.

Revision ID: 0002
Revises: 0001
"""

from alembic import op

from copilot.settings import get_settings

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Create ``documents`` and ``chunks``, sizing the vector from ``embed_dim``."""
    # The width is fixed when the table is created; a different model needs a new table.
    dim = get_settings().embed_dim
    op.execute(
        """
        CREATE TABLE documents (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          directive text NOT NULL UNIQUE, title text NOT NULL,
          edition_date date NOT NULL, source_url text NOT NULL, sha256 text NOT NULL)
        """
    )
    op.execute(
        f"""
        CREATE TABLE chunks (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          document_id bigint NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
          section text NOT NULL, heading text NOT NULL, text text NOT NULL,
          tsv tsvector NOT NULL GENERATED ALWAYS AS
            (to_tsvector('english', heading || ' ' || text)) STORED,
          embedding vector({dim}) NOT NULL, embed_model text NOT NULL)
        """
    )


def downgrade() -> None:
    """Drop ``chunks``, then ``documents``."""
    op.execute("DROP TABLE chunks")
    op.execute("DROP TABLE documents")
