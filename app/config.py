"""Local app settings. Process environment variables override the project .env."""

import os
from pathlib import Path

from pydantic import PositiveFloat, PositiveInt, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(os.getenv("PAPERLENS_ENV", Path(__file__).resolve().parents[1] / ".env"))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE, extra="ignore", hide_input_in_errors=True, env_ignore_empty=True
    )

    PGHOST: str = "postgres-postgresql.services-core.svc.cluster.local"
    PGPORT: PositiveInt = 5432
    PGUSER: str = "postgres"
    PGPASSWORD: SecretStr
    PG_MAINTENANCE_DB: str = "postgres"
    APP_DB: str = "paperlens"
    DB_POOL_MIN_SIZE: PositiveInt = 1
    DB_POOL_MAX_SIZE: PositiveInt = 5
    DB_POOL_TIMEOUT: PositiveInt = 10

    CACHE_ENABLED: bool = True
    CACHE_TTL_SECONDS: PositiveInt = 300
    REDIS_HOST: str = "redis-master.services-core.svc.cluster.local"
    REDIS_PORT: PositiveInt = 6379
    REDIS_PASSWORD: SecretStr | None = None
    REDIS_TIMEOUT_SECONDS: PositiveFloat = 0.5

    LANGFUSE_BASE_URL: str = "https://cloud.langfuse.com"
    LANGFUSE_PUBLIC_KEY: SecretStr | None = None
    LANGFUSE_SECRET_KEY: SecretStr | None = None

    AIRFLOW_DAG_ID: str = "ingest_paper"
    AIRFLOW_URL: str = "http://airflow-api-server.services-core.svc.cluster.local:8080"
    AIRFLOW_USERNAME: str = "admin"
    AIRFLOW_PASSWORD: SecretStr

    ES_URL: str = "https://elasticsearch-es-http.services-core.svc.cluster.local:9200"
    ES_TLS_NAME: str = "elasticsearch-es-http.services-core.svc"
    ES_CA_CERT: Path = Path("es-ca.crt")
    ES_USERNAME: str = "elastic"
    ES_PASSWORD: SecretStr
    ES_INDEX: str = "paper_chunks"
    ES_POOL_MAX_SIZE: PositiveInt = 10
    ES_POOL_TIMEOUT: PositiveInt = 10
    ES_KEEPALIVE_SECONDS: PositiveInt = 30
    EMBEDDING_DIMS: PositiveInt = 1024

    JINA_EMBEDDING_MODEL: str = "jina-embeddings-v3"
    JINA_EMBEDDINGS_URL: str = "https://api.jina.ai/v1/embeddings"
    JINA_API_KEY: SecretStr

    JINA_RERANK_URL: str = "https://api.jina.ai/v1/rerank"
    JINA_RERANK_MODEL: str = "jina-reranker-v2-base-multilingual"
    STARTUP_TIMEOUT_SECONDS: PositiveInt = 10
    HTTP_TIMEOUT_SECONDS: PositiveInt = 60
    SEARCH_DEFAULT_K: PositiveInt = 5
    SEARCH_SNIPPET_CHARS: PositiveInt = 400
    KNN_CANDIDATES: PositiveInt = 50
    RERANK_CANDIDATES: PositiveInt = 20
    RRF_WINDOW: PositiveInt = 20
    RRF_CONSTANT: PositiveInt = 60

    GROQ_BASE_URL: str = "https://api.groq.com"
    GROQ_MODEL: str = "openai/gpt-oss-20b"
    GROQ_API_KEY: SecretStr
    CHAT_HISTORY_MESSAGES: PositiveInt = 6
    CHAT_TOP_K: PositiveInt = 5

    @field_validator("JINA_API_KEY", "GROQ_API_KEY")
    @classmethod
    def nonempty_api_key(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("API key cannot be blank")
        return value

    @field_validator("GROQ_BASE_URL")
    @classmethod
    def groq_root(cls, value):
        # The Groq SDK appends /openai/v1 itself. Accept older .env files too.
        return value.rstrip("/").removesuffix("/openai/v1")

    def postgres(self):
        return {
            "host": self.PGHOST,
            "port": self.PGPORT,
            "user": self.PGUSER,
            "password": self.PGPASSWORD.get_secret_value(),
            "dbname": self.APP_DB,
        }


settings = Settings()
