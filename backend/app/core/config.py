from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

# Apunta al archivo .env en la raíz del repositorio (aegis-ops/.env)
ROOT_DIR = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    PROJECT_NAME: str = "AegisOps API"
    VERSION: str = "0.2.0"

    # Base de datos
    DATABASE_URL: str

    # Seguridad entre n8n y FastAPI
    INTERNAL_WEBHOOK_SECRET: str

    GEMINI_API_KEY: str = ""
    GROQ_API_KEY: str = ""

    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()