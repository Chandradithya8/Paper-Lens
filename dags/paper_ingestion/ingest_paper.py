"""Ingest an arXiv paper using only the GitSync dags/ package."""

import json
import os
import shutil
import sys
from datetime import timedelta
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from airflow.sdk import dag, get_current_context, task

# Airflow can parse this file without adding the GitSync DAG root to sys.path.
dag_root = str(Path(__file__).resolve().parents[1])
if dag_root not in sys.path:
    sys.path.insert(0, dag_root)

from paper_ingestion import config


def run_conf():
    return get_current_context()["dag_run"].conf


def work_dir():
    # A run ID may contain arbitrary characters. Use a safe, stable directory name.
    run_id = get_current_context()["dag_run"].run_id
    return Path(config.variable("INGEST_WORK_DIR")) / str(uuid5(NAMESPACE_URL, run_id))


def mark_failed(context):
    from paper_ingestion import db

    paper_id = context["dag_run"].conf.get("paper_id")
    error = context.get("exception") or context.get("reason") or "Ingestion failed or timed out"
    if paper_id:
        db.finish_paper(paper_id, str(error))


@dag(
    dag_id="ingest_paper",
    schedule=None,
    catchup=False,
    dagrun_timeout=timedelta(minutes=int(os.getenv("DAG_TIMEOUT_MINUTES", "20"))),
    default_args={"retries": 0, "on_failure_callback": mark_failed},
    on_failure_callback=mark_failed,
)
def build_ingestion_dag():
    @task
    def validate_paper():
        from paper_ingestion import db, ingestion

        conf = run_conf()
        ingestion.validate_paper(conf["paper_id"], conf["url"])
        db.start_paper(conf["paper_id"], conf["url"])
        work_dir().mkdir(parents=True, exist_ok=True)

    @task
    def fetch_title():
        from paper_ingestion import db, ingestion

        paper_id = run_conf()["paper_id"]
        title = ingestion.fetch_title(paper_id)
        db.save_title(paper_id, title)
        return title

    @task
    def download_paper():
        from paper_ingestion import ingestion

        pdf = ingestion.download_paper(run_conf()["paper_id"])
        (work_dir() / "paper.pdf").write_bytes(pdf)

    @task
    def extract_pages():
        from paper_ingestion import ingestion

        pages = ingestion.extract_pages(work_dir() / "paper.pdf")
        (work_dir() / "pages.json").write_text(json.dumps(pages))

    @task
    def validate_pages():
        from paper_ingestion import ingestion

        pages = json.loads((work_dir() / "pages.json").read_text())
        ingestion.validate_pages(pages)

    @task
    def chunk_pages():
        from paper_ingestion import ingestion

        pages = json.loads((work_dir() / "pages.json").read_text())
        chunks = ingestion.chunk_pages(pages)
        (work_dir() / "chunks.json").write_text(json.dumps(chunks))

    @task
    def embed_chunks():
        from paper_ingestion import ingestion

        chunks = json.loads((work_dir() / "chunks.json").read_text())
        vectors = ingestion.embed([text for _, _, text in chunks])
        (work_dir() / "vectors.json").write_text(json.dumps(vectors))

    @task
    def index_chunks(title):
        from paper_ingestion import db, ingestion

        conf = run_conf()
        chunks = json.loads((work_dir() / "chunks.json").read_text())
        vectors = json.loads((work_dir() / "vectors.json").read_text())
        ingestion.index_chunks(conf["paper_id"], conf["url"], title, chunks, vectors)
        db.finish_paper(conf["paper_id"])
        return len(chunks)

    @task
    def cleanup():
        shutil.rmtree(work_dir())

    start = validate_paper().as_setup()
    title = fetch_title()
    indexed = index_chunks(title)
    start >> title
    start >> download_paper() >> extract_pages() >> validate_pages() >> chunk_pages() >> embed_chunks() >> indexed
    indexed >> cleanup().as_teardown(setups=start)


ingest_paper_dag = build_ingestion_dag()
