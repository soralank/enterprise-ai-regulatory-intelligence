
from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Enterprise AI Regulatory Intelligence"
    app_version: str = "0.1.0"
    environment: str = "development"
    cors_allowed_origins: list[str] = Field(default_factory=list)
    database_url: str = (
        "postgresql+psycopg://postgres:postgres@localhost:5432/regulatory_ai"
    )
    submission_storage_dir: str = "data/submissions"
    submission_max_bytes: int = 25 * 1024 * 1024
    anthropic_api_key: SecretStr | None = None
    anthropic_model: str = "claude-sonnet-4-5"
    openai_api_key: SecretStr | None = None
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @model_validator(mode="after")
    def reject_production_wildcard_cors(self) -> "Settings":
        if (
            self.environment.lower() == "production"
            and "*" in self.cors_allowed_origins
        ):
            raise ValueError(
                "Wildcard CORS origins are not allowed in production."
            )
        return self


settings = Settings()
