"""Airflow settings. Call these functions only inside tasks and callbacks."""

from airflow.sdk import Connection, Variable


def variable(name):
    value = Variable.get(name)
    if not value:
        raise ValueError(f"Set Airflow Variable {name}")
    return value


def postgres():
    conn = Connection.get("paperlens_postgres")
    if not all((conn.host, conn.port, conn.login, conn.password, conn.schema)):
        raise ValueError("Set host, port, login, password and database on paperlens_postgres")
    return {
        "host": conn.host,
        "port": conn.port,
        "user": conn.login,
        "password": conn.password,
        "dbname": conn.schema,
    }


def elasticsearch():
    conn = Connection.get("paperlens_elasticsearch")
    if not (conn.host and conn.host.startswith("https://") and conn.login and conn.password):
        raise ValueError("Set HTTPS URL, login and password on paperlens_elasticsearch")
    return conn.host, (conn.login, conn.password)


def jina():
    conn = Connection.get("paperlens_jina")
    if not (conn.host and conn.host.startswith("https://") and conn.password):
        raise ValueError("Set HTTPS embeddings URL and API key in the password field on paperlens_jina")
    return conn.host, conn.password
