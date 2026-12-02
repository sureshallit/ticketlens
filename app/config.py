"""Application settings, read from environment variables (12-factor).

Every setting can be overridden with an environment variable prefixed
TICKETLENS_, for example TICKETLENS_LLM_MODE=bedrock. A local .env file is
read too, for development only (it is in .gitignore).
"""
from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="TICKETLENS_", env_file=".env", extra="ignore"
    )

    app_env: Literal["local", "dev", "prod"] = "local"
    log_level: str = "INFO"

    # "fake" returns a canned analysis, so the app runs with no AWS account.
    # "bedrock" calls Amazon Bedrock.
    llm_mode: Literal["fake", "bedrock"] = "fake"
    aws_region: str = "ap-southeast-2"
    bedrock_model_id: str | None = None
    bedrock_timeout_seconds: int = Field(default=30, ge=1, le=120)
    bedrock_max_tokens: int = Field(default=800, ge=100, le=4000)

    # Longer tickets are cut to this many characters before they reach the model.
    max_ticket_chars: int = Field(default=6000, ge=500)

    # Empty means "do not store tickets" (useful before RDS exists).
    database_url: str | None = None
    # At start-up, keep retrying the database this long before giving up. MySQL often
    # starts after the API (a new cluster, a restarted pod), and the API should wait
    # for it instead of crashing and restarting.
    db_startup_timeout_seconds: int = Field(default=90, ge=0, le=600)

    @model_validator(mode="after")
    def bedrock_needs_a_model(self) -> Settings:
        if self.llm_mode == "bedrock" and not self.bedrock_model_id:
            raise ValueError("TICKETLENS_BEDROCK_MODEL_ID is required when TICKETLENS_LLM_MODE=bedrock")
        return self

    @property
    def docs_enabled(self) -> bool:
        return self.app_env != "prod"


@lru_cache
def get_settings() -> Settings:
    return Settings()
