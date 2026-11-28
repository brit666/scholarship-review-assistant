"""Alembic environment. Migrations run as the OWNER role (never the app role)."""

import os

from alembic import context
from sqlalchemy import create_engine

url = os.environ.get("ALEMBIC_URL") or os.environ.get("OWNER_DATABASE_URL", "postgresql+psycopg://owner@db:5432/app")


def run() -> None:
    engine = create_engine(url)
    with engine.connect() as conn:
        context.configure(connection=conn, target_metadata=None)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


run()
