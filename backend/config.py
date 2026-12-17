from __future__ import annotations

import secrets
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
	model_config = SettingsConfigDict(env_file=".env", extra="ignore")

	database_url: str = "sqlite:///./genera.db"
	secret_key: str = Field(default_factory=lambda: secrets.token_urlsafe(32), min_length=32)
	razorpay_key_id: str | None = None
	razorpay_key_secret: str | None = None
	razorpay_webhook_secret: str | None = None
	razorpay_test_mode: bool = True
	smtp_host: str | None = None
	smtp_port: int = 587
	smtp_username: str | None = None
	smtp_password: str | None = None
	smtp_from_email: str | None = None
	smtp_use_tls: bool = True
	mongodb_uri: str | None = None
	mongodb_database: str = "genera"
	groq_api_key: str | None = None
	hindsight_base_url: str | None = None
	hindsight_api_key: str | None = None
	hindsight_bank_id: str = "genera-donor-preferences"
	frontend_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
	upload_dir: Path = Path("uploads")
	max_upload_mb: int = 10


settings = Settings()
