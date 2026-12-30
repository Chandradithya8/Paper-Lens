import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.config import settings


def create_pool():
    return AsyncConnectionPool(
        open=False,
        kwargs={**settings.postgres(), "row_factory": dict_row,
                "connect_timeout": settings.STARTUP_TIMEOUT_SECONDS},
        min_size=settings.DB_POOL_MIN_SIZE,
        max_size=settings.DB_POOL_MAX_SIZE,
        timeout=settings.DB_POOL_TIMEOUT,
        check=AsyncConnectionPool.check_connection,
    )


def setup_database():
    params = dict(
        settings.postgres(),
        connect_timeout=settings.STARTUP_TIMEOUT_SECONDS,
        options=f"-c statement_timeout={settings.STARTUP_TIMEOUT_SECONDS * 1000}",
    )
    maintenance = settings.PG_MAINTENANCE_DB
    name = params["dbname"]
    if name.lower() in {maintenance.lower(), "postgres", "airflow", "template0", "template1"}:
        raise ValueError("APP_DB must be a dedicated application database")

    # PostgreSQL requires CREATE DATABASE to run outside a transaction.
    admin = dict(params, dbname=maintenance)
    with psycopg.connect(**admin, autocommit=True) as conn:
        # Serialize first-time creation across workers. Closing this session releases the lock.
        conn.execute("SELECT pg_advisory_lock(hashtext(%s))", (name,))
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone():
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))

    with psycopg.connect(**params) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("public.papers",))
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


async def claim_paper(pool, paper_id, url):
    """Only a new or failed paper returns a row from the atomic upsert."""
    async with pool.connection() as conn:
        cursor = await conn.execute("""
            INSERT INTO public.papers (paper_id, url) VALUES (%s, %s)
            ON CONFLICT (paper_id) DO UPDATE
            SET status = 'processing', url = EXCLUDED.url, error = NULL, updated_at = now()
            WHERE papers.status = 'failed'
            RETURNING paper_id, url, title, status
        """, (paper_id, url))
        paper = await cursor.fetchone()
        if paper:
            return paper, True

        cursor = await conn.execute("""
            SELECT paper_id, url, title, status FROM public.papers WHERE paper_id = %s
        """, (paper_id,))
        return await cursor.fetchone(), False


async def fail_trigger(pool, paper_id, error):
    async with pool.connection() as conn:
        await conn.execute("""
            UPDATE public.papers SET status = 'failed', error = %s, updated_at = now()
            WHERE paper_id = %s AND status = 'processing'
        """, (error, paper_id))


async def list_papers(pool):
    async with pool.connection() as conn:
        cursor = await conn.execute("""
            SELECT paper_id, url, title, status FROM public.papers ORDER BY created_at DESC
        """)
        return await cursor.fetchall()


async def get_paper_status(pool, paper_id):
    async with pool.connection() as conn:
        cursor = await conn.execute("""
            SELECT paper_id, title, status, error
            FROM public.papers WHERE paper_id = %s
        """, (paper_id,))
        return await cursor.fetchone()
