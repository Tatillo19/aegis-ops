from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_ENV = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    PROJECT_NAME: str = "AegisOps"
    VERSION: str = "2.5.0"
    DATABASE_URL: str
    INTERNAL_WEBHOOK_SECRET: str = ""
    ALERT_WEBHOOK_URL: str = ""
    GEMINI_API_KEY: str = ""
    GROQ_API_KEY: str = ""
    JWT_SECRET_KEY: str = "aegisops-enterprise-jwt-secret-2026"
    JWT_EXPIRE_MINUTES: int = 480

    model_config = SettingsConfigDict(
        env_file=str(ROOT_ENV) if ROOT_ENV.exists() else ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()