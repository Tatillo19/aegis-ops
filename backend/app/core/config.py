from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    PROJECT_NAME: str = "AegisOps"
    VERSION: str = "0.1.0"
    DATABASE_URL: str
    INTERNAL_WEBHOOK_SECRET: str = ""
    GEMINI_API_KEY: str = ""
    GROQ_API_KEY: str = ""

    model_config = SettingsConfigDict(env_file="../.env", extra="ignore")


settings = Settings()