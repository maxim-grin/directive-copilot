"""The metrics_reader role, and the metrics views and grants it reads for Grafana.

Revision ID: 0009
Revises: 0008
"""

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | None = None
depends_on: str | None = None

# First sentence of copilot.graph._OFF_TOPIC_ANSWER; a test keeps the two equal.
OFF_TOPIC_SENTENCE = "Sorry, I can't help with that."


def upgrade() -> None:
    """Create the ``metrics_reader`` role if the cluster has none, then the views.

    The views are owned by the migration user, so the reader needs no table
    grant: only USAGE on the schema and SELECT on the two views.

    The statements repeat ``copilot/metrics_role.sql`` on purpose: a migration
    must not depend on a file that may change later.
    """
    op.execute(
        """
        DO $$
        BEGIN
          IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'metrics_reader') THEN
            CREATE ROLE metrics_reader NOLOGIN;
          END IF;
        END $$
        """
    )
    op.execute("ALTER ROLE metrics_reader SET default_transaction_read_only = on")
    op.execute("ALTER ROLE metrics_reader SET statement_timeout = '10s'")
    op.execute("CREATE SCHEMA metrics")
    # Older refusals (other wording) do not match and count as "couldn't find".
    off_topic = (
        OFF_TOPIC_SENTENCE.replace(".", r"\.")
        .replace("'", "['\u2019]")
        .replace("'", "''")
    )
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
    op.execute(
        """
        CREATE VIEW metrics.usage AS
        SELECT run_id, created_at, node, kind, model,
          input_tokens, output_tokens, cost_usd
        FROM llm_usage WHERE run_id IS NOT NULL
        """
    )
    op.execute("GRANT USAGE ON SCHEMA metrics TO metrics_reader")
    op.execute("GRANT SELECT ON metrics.runs, metrics.usage TO metrics_reader")


def downgrade() -> None:
    """Drop the views and schema, but not the role.

    Roles belong to the cluster, and other databases may use this one.
    """
    op.execute("DROP VIEW metrics.runs, metrics.usage")
    op.execute("DROP SCHEMA metrics")
