import psycopg
from psycopg import sql

from app.config import settings


def setup_database():
    params = settings.postgres()
    maintenance = settings.PG_MAINTENANCE_DB
    name = params["dbname"]
    if name.lower() in {maintenance.lower(), "postgres", "airflow", "template0", "template1"}:
        raise ValueError("APP_DB must be a dedicated application database")

    # PostgreSQL requires CREATE DATABASE to run outside a transaction.
    admin = dict(params, dbname=maintenance)
    with psycopg.connect(**admin, autocommit=True) as conn:
        version = conn.execute("SHOW server_version").fetchone()[0]
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone():
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))

    with psycopg.connect(**params) as conn:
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
