"""Step times, failure reason and passages per run; the metrics views follow.

Revision ID: 0010
Revises: 0009
"""

from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | None = None
depends_on: str | None = None

# First sentence of copilot.graph._OFF_TOPIC_ANSWER; a test keeps the two equal.
OFF_TOPIC_SENTENCE = "Sorry, I can't help with that."
_OFF_TOPIC = (
    OFF_TOPIC_SENTENCE.replace(".", r"\.").replace("'", "['\u2019]").replace("'", "''")
)


def upgrade() -> None:
    """Add the run columns and ``run_passages``, then recreate ``metrics.runs``.

    ``was_held`` is true or false for every graded run: a grade without a
    confidence or threshold is held, as an unreadable judge reply is. Only a
    run without a grade gives NULL.
    """
    op.execute(
        """
        ALTER TABLE runs
          ADD COLUMN finished_at timestamptz,
          ADD COLUMN search_seconds double precision,
          ADD COLUMN answer_seconds double precision,
          ADD COLUMN grade_seconds double precision,
          ADD COLUMN failure_reason text
        """
    )
    op.execute(
        """
        CREATE TABLE run_passages (
          run_id bigint NOT NULL REFERENCES runs,
          rank int NOT NULL,
          chunk_id bigint,
          directive text,
          section text,
          PRIMARY KEY (run_id, rank))
        """
    )
    op.execute("DROP VIEW metrics.runs")
    off_topic = _OFF_TOPIC
    op.execute(
        f"""
        CREATE VIEW metrics.runs AS
        SELECT r.id, r.created_at, r.status,
          (r.draft->>'answerable')::boolean AS answerable,
          coalesce(r.final_answer->>'answer' ~ '^{off_topic}', false) AS off_topic,
          CASE WHEN jsonb_typeof(r.grade) = 'object'
            THEN coalesce(g.confidence < g.threshold, true) END AS was_held,
          CASE
            WHEN jsonb_typeof(r.grade) IS DISTINCT FROM 'object' THEN NULL
            WHEN coalesce(g.confidence < g.threshold, true) = false THEN NULL
            WHEN NOT g.checks_ok THEN 'quote check'
            WHEN g.supported < g.threshold THEN 'supported'
            WHEN g.supported IS NULL OR g.on_topic IS NULL THEN 'no verdict'
            WHEN g.on_topic < g.threshold THEN 'on topic'
            ELSE 'no verdict'
          END AS held_reason,
          rv.decision AS review_decision,
          extract(epoch FROM coalesce(r.finished_at, u.first_at) - r.created_at)
            AS seconds_to_answer,
          coalesce(u.input_tokens, 0) AS input_tokens,
          coalesce(u.output_tokens, 0) AS output_tokens,
          CASE WHEN u.n > 0 AND u.unpriced = 0 THEN u.cost_usd END AS cost_usd,
          (u.n IS NULL OR u.unpriced > 0) AS cost_unknown,
          r.finished_at, r.search_seconds, r.answer_seconds, r.grade_seconds,
          r.failure_reason
        FROM runs r
        LEFT JOIN reviews rv ON rv.run_id = r.id
        CROSS JOIN LATERAL (SELECT
          (r.grade->>'checks_ok')::boolean AS checks_ok,
          (r.grade->>'supported')::float AS supported,
          (r.grade->>'on_topic')::float AS on_topic,
          (r.grade->>'confidence')::float AS confidence,
          (r.grade->>'threshold')::float AS threshold) g
        LEFT JOIN LATERAL (
          SELECT count(*) AS n, min(created_at) AS first_at,
            sum(input_tokens) AS input_tokens, sum(output_tokens) AS output_tokens,
            sum(cost_usd) AS cost_usd,
            count(*) FILTER (WHERE cost_usd IS NULL) AS unpriced
          FROM llm_usage WHERE run_id = r.id) u ON u.n > 0
        """
    )
    op.execute(
        """
        CREATE VIEW metrics.passages AS
        SELECT run_id, rank, directive, section FROM run_passages
        """
    )
    op.execute("GRANT SELECT ON metrics.runs, metrics.passages TO metrics_reader")


def downgrade() -> None:
    """Restore the 0009 view and its grant, then drop what 0010 added."""
    op.execute("DROP VIEW metrics.passages, metrics.runs")
    op.execute("DROP TABLE run_passages")
    op.execute(
        """
        ALTER TABLE runs
          DROP COLUMN finished_at, DROP COLUMN search_seconds,
          DROP COLUMN answer_seconds, DROP COLUMN grade_seconds,
          DROP COLUMN failure_reason
        """
    )
    off_topic = _OFF_TOPIC
    op.execute(
        f"""
        CREATE VIEW metrics.runs AS
        SELECT r.id, r.created_at, r.status,
          (r.draft->>'answerable')::boolean AS answerable,
          coalesce(r.final_answer->>'answer' ~ '^{off_topic}', false) AS off_topic,
          (g.confidence < g.threshold) AS was_held,
          CASE
            WHEN NOT coalesce(g.confidence < g.threshold, false) THEN NULL
            WHEN NOT g.checks_ok THEN 'quote check'
            WHEN g.supported < g.threshold THEN 'supported'
            WHEN g.supported IS NULL OR g.on_topic IS NULL THEN 'no verdict'
            WHEN g.on_topic < g.threshold THEN 'on topic'
          END AS held_reason,
          rv.decision AS review_decision,
          extract(epoch FROM u.first_at - r.created_at) AS seconds_to_answer,
          coalesce(u.input_tokens, 0) AS input_tokens,
          coalesce(u.output_tokens, 0) AS output_tokens,
          CASE WHEN u.n > 0 AND u.unpriced = 0 THEN u.cost_usd END AS cost_usd,
          (u.n IS NULL OR u.unpriced > 0) AS cost_unknown
        FROM runs r
        LEFT JOIN reviews rv ON rv.run_id = r.id
        CROSS JOIN LATERAL (SELECT
          (r.grade->>'checks_ok')::boolean AS checks_ok,
          (r.grade->>'supported')::float AS supported,
          (r.grade->>'on_topic')::float AS on_topic,
          (r.grade->>'confidence')::float AS confidence,
          (r.grade->>'threshold')::float AS threshold) g
        LEFT JOIN LATERAL (
          SELECT count(*) AS n, min(created_at) AS first_at,
            sum(input_tokens) AS input_tokens, sum(output_tokens) AS output_tokens,
            sum(cost_usd) AS cost_usd,
            count(*) FILTER (WHERE cost_usd IS NULL) AS unpriced
          FROM llm_usage WHERE run_id = r.id) u ON u.n > 0
        """
    )
    op.execute("GRANT SELECT ON metrics.runs TO metrics_reader")
