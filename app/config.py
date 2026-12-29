import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env", interpolate=False)


def required(name):
    value = os.getenv(name)
    if not value:
        raise ValueError(f"Set {name} in .env")
    return value


APP_DB = required("APP_DB")
PG_MAINTENANCE_DB = required("PG_MAINTENANCE_DB")
AIRFLOW_URL = required("AIRFLOW_URL")
ES_URL = required("ES_URL")
ES_TLS_NAME = required("ES_TLS_NAME")
ES_CA_CERT = ROOT / required("ES_CA_CERT")
ES_INDEX = required("ES_INDEX")
EMBEDDING_DIMS = int(required("EMBEDDING_DIMS"))
