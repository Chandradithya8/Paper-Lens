"""PostgreSQL status updates for Airflow ingestion tasks and callbacks."""

import psycopg

from paper_ingestion import config


def start_paper(paper_id, url):
    """Allow manual DAG runs as well as rows already queued by the API."""
    with psycopg.connect(**config.postgres()) as conn:
        conn.execute("""
            INSERT INTO public.papers (paper_id, url) VALUES (%s, %s)
            ON CONFLICT (paper_id) DO UPDATE
            SET url = EXCLUDED.url, status = 'processing', error = NULL, updated_at = now()
        """, (paper_id, url))


def save_title(paper_id, title):
    with psycopg.connect(**config.postgres()) as conn:
        conn.execute("""
            UPDATE public.papers SET title = %s, updated_at = now()
            WHERE paper_id = %s AND status = 'processing'
        """, (title, paper_id))


def finish_paper(paper_id, error=None):
    status = "failed" if error else "succeeded"
    with psycopg.connect(**config.postgres()) as conn:
        conn.execute("""
            UPDATE public.papers SET status = %s, error = %s, updated_at = now()
            WHERE paper_id = %s AND status = 'processing'
        """, (status, error, paper_id))
