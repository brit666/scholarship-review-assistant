"""Documents, extractions, AI usage counter and cache (CLAUDE.md sections 6.3, 11). Raw SQL on purpose."""

from pathlib import Path

from alembic import op

revision = "0002"
down_revision = "0001"

SQL = Path(__file__).resolve().parent.parent / "sql" / "0002_documents_ai.sql"


def upgrade() -> None:
    op.execute(SQL.read_text(encoding="utf-8"))


def downgrade() -> None:
    raise RuntimeError("Irreversible by design: restore from backup instead (docs/RUNBOOK.md).")
