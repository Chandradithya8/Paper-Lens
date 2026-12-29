import psycopg
from psycopg import sql

from app import config


def connect(database=config.APP_DB, *, autocommit=False):
    return psycopg.connect(
        host=config.required("PGHOST"),
        port=config.required("PGPORT"),
        user=config.required("PGUSER"),
        password=config.required("PGPASSWORD"),
        dbname=database,
        autocommit=autocommit,
    )


def setup_database():
    name = config.APP_DB
    if name.lower() in {config.PG_MAINTENANCE_DB.lower(), "postgres", "airflow", "template0", "template1"}:
        raise ValueError("APP_DB must be a dedicated application database")

    # PostgreSQL requires CREATE DATABASE to run outside a transaction.
    with connect(config.PG_MAINTENANCE_DB, autocommit=True) as conn:
        version = conn.execute("SHOW server_version").fetchone()[0]
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone():
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))

    with connect() as conn:
        if conn.execute("SELECT to_regclass('dag_run')").fetchone()[0]:
            raise ValueError("Refusing to use an Airflow metadata database")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS public.papers (
                paper_id TEXT PRIMARY KEY,
                url TEXT NOT NULL,
                title TEXT,
                status TEXT NOT NULL DEFAULT 'processing'
                    CHECK (status IN ('processing', 'succeeded', 'failed')),
                error TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
        """)
        conn.execute("""
            SELECT paper_id, url, title, status, error, created_at, updated_at
            FROM public.papers LIMIT 0
        """)
    print(f"PostgreSQL {version} verified, {name}.public.papers ready")
