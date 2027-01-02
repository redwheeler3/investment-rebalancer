"""Run on the caller's transaction, including for a private in-memory rehearsal."""

from alembic import context

context.configure(
    connection=context.config.attributes["connection"], transactional_ddl=True
)
context.run_migrations()
