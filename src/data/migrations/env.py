from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

# Import all models to ensure they are registered on Base.metadata
from src.config.settings import settings
from src.data.clients.postgres_client import AR_SCHEMA, Base

config = context.config
config.set_main_option("sqlalchemy.url", settings.DB_SYNC_URL)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def include_name(name, type_, parent_names):
    if type_ == "schema":
        return name in [AR_SCHEMA]
    if type_ == "table":
        schema_name = parent_names.get("schema_name")
        return schema_name in [None, AR_SCHEMA]
    return True


def include_object(object, name, type_, reflected, compare_to):
    # Do not include anything in the 'auth' schema
    return getattr(object, "schema", None) != "auth"


def run_migrations_offline() -> None:
    context.configure(
        url=settings.DB_SYNC_URL,
        target_metadata=target_metadata,
        include_schemas=True,
        include_name=include_name,
        include_object=include_object,
        version_table_schema=AR_SCHEMA,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.execute(f"CREATE SCHEMA IF NOT EXISTS {AR_SCHEMA}")
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        connection.execute(sa_text(f"CREATE SCHEMA IF NOT EXISTS {AR_SCHEMA}"))
        connection.commit()
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_schemas=True,
            include_name=include_name,
            include_object=include_object,
            version_table_schema=AR_SCHEMA,
        )

        with context.begin_transaction():
            context.run_migrations()


def sa_text(statement: str):
    from sqlalchemy import text

    return text(statement)


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
