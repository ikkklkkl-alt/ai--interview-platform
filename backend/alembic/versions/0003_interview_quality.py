"""Resume snapshots, evidence-based scoring, one optional follow-up.

Revision ID: 0003
Revises: 0002
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("interview_sessions", sa.Column("resume_snapshot", JSONB(), nullable=True))
    # 旧会话无法恢复创建时的画像。明确标记为升级时快照，固定后续重试输入。
    op.execute("""
        UPDATE interview_sessions AS session
        SET resume_snapshot = COALESCE(resume.parsed_data, '{}'::jsonb)
            || '{"_snapshot_origin":"upgrade"}'::jsonb
        FROM resumes AS resume
        WHERE session.resume_id = resume.id
    """)
    op.add_column("interview_questions", sa.Column("resume_evidence", JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False))
    op.add_column("interview_answers", sa.Column("evaluation", JSONB(), nullable=True))
    op.create_table(
        "interview_follow_ups",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("question_id", sa.Integer(), sa.ForeignKey("interview_questions.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("target", sa.Text(), nullable=False),
        sa.Column("expected_points", JSONB(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("answer_content", sa.Text()),
        sa.Column("score", sa.Float()),
        sa.Column("feedback", sa.Text()),
        sa.Column("suggested_answer", sa.Text()),
        sa.Column("evaluation", JSONB()),
    )


def downgrade():
    op.drop_table("interview_follow_ups")
    op.drop_column("interview_answers", "evaluation")
    op.drop_column("interview_questions", "resume_evidence")
    op.drop_column("interview_sessions", "resume_snapshot")
