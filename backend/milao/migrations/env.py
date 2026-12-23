"""Alembic asks this file how to run. `milao.db.upgrade` hands over the connection."""

from alembic import context

from milao.db import Base

connection = context.config.attributes["connection"]
context.configure(connection=connection, target_metadata=Base.metadata, render_as_batch=True)
context.run_migrations()
