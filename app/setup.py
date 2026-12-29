"""Run from the project root with python -m app.setup."""

import ssl

import httpx
import psycopg

from app import db
from app.config import ENV_FILE, settings


def verify_airflow():
    with httpx.Client(base_url=settings.AIRFLOW_URL) as client:
        version = client.get("/api/v2/version").raise_for_status().json()["version"]
        response = client.post("/auth/token", json={
            "username": settings.AIRFLOW_USERNAME,
            "password": settings.AIRFLOW_PASSWORD.get_secret_value(),
        })
        token = response.raise_for_status().json()["access_token"]
        client.get("/api/v2/dags", params={"limit": 1},
                   headers={"Authorization": f"Bearer {token}"}).raise_for_status()
    print(f"Airflow {version} authenticated, DAG list accessible")


def setup_index():
    fields = {
        "paper_id": {"type": "keyword"},
        "title": {"type": "text"},
        "url": {"type": "keyword"},
        "page": {"type": "integer"},
        "text": {"type": "text"},
        "embedding": {
            "type": "dense_vector",
            "dims": settings.EMBEDDING_DIMS,
            "index": True,
            "similarity": "cosine",
        },
    }
    index = settings.ES_INDEX
    auth = (settings.ES_USERNAME, settings.ES_PASSWORD.get_secret_value())
    tls = ssl.create_default_context(cafile=str(ENV_FILE.parent / settings.ES_CA_CERT))
    # The local port forward serves a certificate for the Kubernetes service.
    with httpx.Client(base_url=settings.ES_URL, auth=auth, verify=tls) as client:
        def request(method, path, **kwargs):
            return client.request(method, path, extensions={"sni_hostname": settings.ES_TLS_NAME}, **kwargs)

        version = request("GET", "/").raise_for_status().json()["version"]["number"]
        exists = request("HEAD", f"/{index}")
        if exists.status_code == 404:
            request("PUT", f"/{index}", json={"mappings": {"properties": fields}}).raise_for_status()
        else:
            exists.raise_for_status()

        mapping = request("GET", f"/{index}/_mapping").raise_for_status().json()
        actual = mapping[index]["mappings"].get("properties", {})
        for field, expected in fields.items():
            if not expected.items() <= actual.get(field, {}).items():
                raise ValueError(f"Incompatible mapping for {index}.{field}")
    print(f"Elasticsearch {version} verified, {index} mapping ready")


if __name__ == "__main__":
    failed = False
    for check in (verify_airflow, db.setup_database, setup_index):
        try:
            check()
        except (ValueError, OSError, httpx.HTTPError, psycopg.Error) as exc:
            print(f"{check.__name__} failed: {exc}")
            failed = True
    raise SystemExit(int(failed))
