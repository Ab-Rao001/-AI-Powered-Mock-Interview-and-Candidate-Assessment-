"""Apply database migrations, preserving databases created by the pre-Alembic app."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from app.database import Base, engine
from app import models  # noqa: F401 - registers model metadata

config = Config(str(ROOT / "alembic.ini"))
inspector = inspect(engine)
tables = set(inspector.get_table_names())
managed_tables = set(Base.metadata.tables)
legacy_tables = tables - {"alembic_version"}

if legacy_tables and "alembic_version" not in tables:
    missing = managed_tables - legacy_tables
    if missing:
        raise SystemExit(
            "Database has a partial legacy schema. Back up the database, then complete the "
            f"schema manually before migrating. Missing tables: {', '.join(sorted(missing))}"
        )
    print("Existing schema detected; recording the baseline migration without changing data.")
    command.stamp(config, "head")
else:
    command.upgrade(config, "head")

print("Database schema is current.")
