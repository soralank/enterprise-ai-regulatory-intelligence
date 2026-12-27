
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, inspect, pool, text

from backend.app.core.config import settings
from backend.app.services.investigation_repository import (
    _install_postgresql_transaction_objects,
    _investigation_items,
    _investigations,
    _message_errors,
    _messages,
    _transaction_log,
    metadata,
)

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Use the application's configured database connection.
# Escape percent signs for ConfigParser interpolation.
config.set_main_option(
    "sqlalchemy.url",
    settings.database_url.replace("%", "%%"),
)

target_metadata = metadata

LEGACY_CORE_TABLES = (
    _messages,
    _message_errors,
    _transaction_log,
    _investigations,
    _investigation_items,
)


def include_object(object, name, type_, reflected, compare_to):
    # Preserve the PostgreSQL-specific index installed by the repository.
    return not (
        type_ == "index"
        and name == "eairi_uq_transaction_current_identity"
        and reflected
        and compare_to is None
    )


def _is_upgrade_command() -> bool:
    command = getattr(getattr(config, "cmd_opts", None), "cmd", None)
    if command is not None and command:
        return getattr(command[0], "__name__", None) == "upgrade"
    return bool(config.attributes.get("initialize_empty_schema"))


def _bootstrap_empty_postgresql_schema(connection) -> None:
    if connection.dialect.name != "postgresql" or not _is_upgrade_command():
        return

    with connection.begin():
        schema_name = connection.execute(
            text("SELECT current_schema()")
        ).scalar_one()
        inspector = inspect(connection)
        table_names = set(inspector.get_table_names(schema=schema_name))
        core_names = {table.name for table in LEGACY_CORE_TABLES}

        if "alembic_version" in table_names:
            missing = core_names - table_names
            if missing:
                raise RuntimeError(
                    "The Alembic version table exists, but required legacy "
                    f"tables are missing: {', '.join(sorted(missing))}."
                )
            return

        if table_names:
            raise RuntimeError(
                "Refusing to bootstrap an unversioned, non-empty PostgreSQL "
                f"schema ({schema_name}). Reconcile or explicitly stamp the "
                "existing schema before running Alembic."
            )

        server_version = connection.execute(
            text("SELECT current_setting('server_version_num')::integer")
        ).scalar_one()
        if not 170000 <= server_version < 180000:
            raise RuntimeError(
                "Clean PostgreSQL initialization requires PostgreSQL 17."
            )

        vector_available = connection.execute(
            text(
                "SELECT EXISTS ("
                "SELECT 1 FROM pg_available_extensions WHERE name = 'vector'"
                ")"
            )
        ).scalar_one()
        if not vector_available:
            raise RuntimeError(
                "The PostgreSQL vector extension is unavailable. Install "
                "pgvector on the server before running Alembic."
            )

        connection.exec_driver_sql(
            "CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public"
        )
        schema_connection = connection.execution_options(
            schema_translate_map={None: schema_name}
        )
        metadata.create_all(
            schema_connection,
            tables=list(LEGACY_CORE_TABLES),
        )
        _install_postgresql_transaction_objects(connection)


def run_migrations_offline() -> None:
    url = settings.database_url

    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        include_object=include_object,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        _bootstrap_empty_postgresql_schema(connection)
        if connection.dialect.name == "postgresql":
            with connection.begin():
                version_table_schema = connection.execute(
                    text("SELECT current_schema()")
                ).scalar_one()
        else:
            version_table_schema = None
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            version_table_schema=version_table_schema,
            compare_type=True,
            include_object=include_object,
        )

        with context.begin_transaction():
            context.run_migrations()

    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
