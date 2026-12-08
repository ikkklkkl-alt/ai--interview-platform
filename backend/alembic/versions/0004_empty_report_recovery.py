"""Allow users to retry completed reports with an entirely empty narrative."""
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        WITH retryable AS (
            UPDATE interview_sessions AS s
               SET report_status = 'failed'
              FROM interview_reports AS r
             WHERE r.session_id = s.id
               AND s.status = 'completed' AND s.report_status = 'ready'
               AND r.summary ~ '^[[:space:]]*$'
               AND r.strengths = '[]'::jsonb
               AND r.improvements = '[]'::jsonb
               AND r.action_plan = '[]'::jsonb
            RETURNING s.id
        )
        UPDATE ai_tasks AS t
           SET status = 'failed', error_code = 'empty_report'
          FROM retryable
         WHERE t.kind = 'generate_report' AND t.entity_id = retryable.id
           AND t.status = 'completed'
    """)


def downgrade():
    # Preserve report repairs and retries performed after the upgrade.
    pass
