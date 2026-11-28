"""Schema, composite tenant FKs, RLS, triggers (CLAUDE.md section 6). Raw SQL on purpose."""

from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None

SQL = Path(__file__).resolve().parent.parent / "sql" / "0001_schema.sql"


def upgrade() -> None:
    op.execute(SQL.read_text(encoding="utf-8"))


def downgrade() -> None:
    raise RuntimeError("Irreversible by design: restore from backup instead (docs/RUNBOOK.md).")
