from pydantic_settings import BaseSettings, SettingsConfigDict


def _normalise(url: str) -> str:
    """Force the psycopg 3 driver whatever URL scheme Neon gives us."""
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+psycopg://", 1)
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


class Settings(BaseSettings):
    # Runtime connection used by the API. On Neon this is the POOLED
    # endpoint (host contains "-pooler").
    database_url: str

    # Connection used by Alembic. On Neon this is the DIRECT endpoint,
    # because DDL and alembic's version bookkeeping should not go through
    # PgBouncer. Falls back to DATABASE_URL for local Postgres.
    migration_database_url: str | None = None

    log_level: str = "INFO"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def sqlalchemy_database_url(self) -> str:
        return _normalise(self.database_url)

    @property
    def sqlalchemy_migration_url(self) -> str:
        return _normalise(self.migration_database_url or self.database_url)


settings = Settings()
