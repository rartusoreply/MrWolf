from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class AnalystToolSettings(BaseSettings):
    """Settings loaded from environment; credentials remain SecretStr values."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    search_endpoint: str = Field(
        validation_alias=AliasChoices("MRWOLF_SEARCH_ENDPOINT", "AZURE_SEARCH_ENDPOINT")
    )
    search_api_key: SecretStr = Field(
        validation_alias=AliasChoices("MRWOLF_SEARCH_API_KEY", "AZURE_SEARCH_API_KEY")
    )
    save_url: SecretStr = Field(
        validation_alias=AliasChoices("MRWOLF_SAVE_URL", "POWER_AUTOMATE_SAVE_URL")
    )
    verify_url: SecretStr = Field(
        validation_alias=AliasChoices("MRWOLF_VERIFY_URL", "POWER_AUTOMATE_VERIFY_URL")
    )
    http_timeout_seconds: float = Field(
        default=30.0,
        ge=1.0,
        le=120.0,
        validation_alias=AliasChoices("MRWOLF_HTTP_TIMEOUT_SECONDS", "HTTP_TIMEOUT_SECONDS"),
    )
    retry_backoff_seconds: float = Field(
        default=0.5,
        ge=0.0,
        le=10.0,
        validation_alias=AliasChoices("MRWOLF_RETRY_BACKOFF_SECONDS", "RETRY_BACKOFF_SECONDS"),
    )

    @field_validator("search_endpoint")
    @classmethod
    def validate_search_endpoint(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        parts = urlsplit(value)
        if parts.scheme != "https" or not parts.netloc:
            raise ValueError("L'endpoint Azure AI Search deve essere HTTPS.")
        if parts.query or parts.fragment:
            raise ValueError("L'endpoint Search non deve contenere query o frammenti.")
        return value

    @field_validator("save_url", "verify_url")
    @classmethod
    def validate_power_automate_url(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value().strip()
        parts = urlsplit(raw)
        if parts.scheme != "https" or not parts.netloc:
            raise ValueError("Gli URL Power Automate devono essere HTTPS.")
        query = parse_qs(parts.query)
        required = {"api-version", "sp", "sv", "sig"}
        if not required.issubset(query):
            raise ValueError("L'URL Power Automate firmato è incompleto.")
        return SecretStr(raw)
