"""Track task attempts and deduplicate interview creation.

Revision ID: 0002
Revises: 0001
"""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ai_tasks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("entity_id", sa.Integer(), nullable=False),
        sa.Column("token", sa.String(36), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("error_code", sa.String(64)),
        sa.UniqueConstraint("kind", "entity_id", name="uq_ai_task_entity"),
    )
    op.add_column("interview_sessions", sa.Column("request_key", sa.String(128)))
    op.create_unique_constraint("uq_interview_request", "interview_sessions", ["user_id", "request_key"])
    # 旧版没有执行令牌，部署时应先停旧 Worker；未完成操作改为失败以便安全重试。
    op.execute("UPDATE resumes SET parse_status='failed', parse_error='服务已升级，请重试解析' WHERE parse_status IN ('pending', 'parsing')")
    op.execute("UPDATE resumes SET job_match_status='failed', job_match_error='服务已升级，请重试匹配' WHERE job_match_status='processing'")
    op.execute("UPDATE interview_sessions SET status='failed' WHERE status='generating'")
    op.execute("UPDATE interview_sessions SET report_status='failed' WHERE report_status='processing'")
    op.execute("UPDATE interview_answers SET status='failed' WHERE status='processing'")


def downgrade():
    op.drop_constraint("uq_interview_request", "interview_sessions", type_="unique")
    op.drop_column("interview_sessions", "request_key")
    op.drop_table("ai_tasks")
