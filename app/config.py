"""Local app settings. Process environment variables override the project .env."""

import os
from pathlib import Path

from pydantic import PositiveInt, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(os.getenv("PAPERLENS_ENV", Path(__file__).resolve().parents[1] / ".env"))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE, extra="ignore", hide_input_in_errors=True, env_ignore_empty=True
    )

    PGHOST: str
    PGPORT: PositiveInt
    PGUSER: str
    PGPASSWORD: SecretStr
    PG_MAINTENANCE_DB: str
    APP_DB: str
    DB_POOL_MIN_SIZE: PositiveInt = 1
    DB_POOL_MAX_SIZE: PositiveInt = 5
    DB_POOL_TIMEOUT: PositiveInt = 10

    AIRFLOW_DAG_ID: str
    AIRFLOW_URL: str
    AIRFLOW_USERNAME: str
    AIRFLOW_PASSWORD: SecretStr

    ES_URL: str
    ES_TLS_NAME: str
    ES_CA_CERT: Path
    ES_USERNAME: str
    ES_PASSWORD: SecretStr
    ES_INDEX: str
    ES_POOL_MAX_SIZE: PositiveInt = 10
    ES_POOL_TIMEOUT: PositiveInt = 10
    ES_KEEPALIVE_SECONDS: PositiveInt = 30
    EMBEDDING_DIMS: PositiveInt

    JINA_EMBEDDING_MODEL: str
    JINA_EMBEDDINGS_URL: str
    JINA_API_KEY: SecretStr | None = None

    JINA_RERANK_URL: str
    JINA_RERANK_MODEL: str
    STARTUP_TIMEOUT_SECONDS: PositiveInt = 10
    HTTP_TIMEOUT_SECONDS: PositiveInt
    SEARCH_DEFAULT_K: PositiveInt
    SEARCH_SNIPPET_CHARS: PositiveInt
    KNN_CANDIDATES: PositiveInt
    RERANK_CANDIDATES: PositiveInt
    RRF_WINDOW: PositiveInt
    RRF_CONSTANT: PositiveInt

    GROQ_BASE_URL: str
    GROQ_MODEL: str
    GROQ_API_KEY: SecretStr | None = None
    CHAT_HISTORY_MESSAGES: PositiveInt
    CHAT_TOP_K: PositiveInt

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
