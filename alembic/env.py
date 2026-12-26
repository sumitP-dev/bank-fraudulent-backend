from alembic import context
from sqlalchemy import create_engine, pool

from app.config import OwnerSettings
from app.models import Base
from app.models.base import UtcDateTime


def render_item(type_, obj, autogen_context):
    # Migrations must not depend on application types that may change later.
    if type_ == "type" and isinstance(obj, UtcDateTime):
        return "sa.DateTime(timezone=True)"
    return False


def run_migrations() -> None:
    if context.is_offline_mode():
        raise SystemExit("Offline migrations are not supported")
    # Tests pass their own throwaway database here.
    url = context.config.attributes.get("url") or OwnerSettings().database_url
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=Base.metadata,
            render_item=render_item,
        )
        with context.begin_transaction():
            context.run_migrations()


run_migrations()
