"""Asked questions, the runs answering them and the model usage of each run.

Revision ID: 0004
Revises: 0003
"""

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Create ``questions``, ``runs`` and ``llm_usage``."""
    op.execute(
        """
        CREATE TABLE questions (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          text text NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now())
        """
    )
    op.execute(
        """
        CREATE TABLE runs (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          question_id bigint NOT NULL REFERENCES questions,
          user_id bigint NOT NULL REFERENCES users,
          thread_id uuid NOT NULL,
          status text NOT NULL CHECK (status IN (
            'running', 'answered', 'failed', 'pending_review',
            'approved', 'edited', 'rejected')),
          draft jsonb,
          grade jsonb,
          final_answer jsonb,
          judge text,
          profile text NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now(),
          resolved_at timestamptz)
        """
    )
    # eval_run_id has no foreign key: there is no table of eval runs to name yet.
    op.execute(
        """
        CREATE TABLE llm_usage (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          run_id bigint REFERENCES runs,
          eval_run_id bigint,
          node text NOT NULL,
          kind text NOT NULL CHECK (kind IN ('chat', 'embedding', 'judge')),
          provider text NOT NULL,
          model text NOT NULL,
          input_tokens integer NOT NULL,
          output_tokens integer NOT NULL,
          cost_usd numeric(10,6),
          created_at timestamptz NOT NULL DEFAULT now())
        """
    )
    op.execute("CREATE INDEX runs_created_at_idx ON runs (created_at)")
    op.execute("CREATE INDEX runs_user_id_created_at_idx ON runs (user_id, created_at)")
    op.execute("CREATE INDEX llm_usage_run_id_idx ON llm_usage (run_id)")


def downgrade() -> None:
    """Drop the three tables, referencing ones first."""
    op.execute("DROP TABLE llm_usage, runs, questions")
