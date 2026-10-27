from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env")

    database_url: str = "postgresql+psycopg://locasync:locasync@localhost:5432/locasync"
    redis_url: str = "redis://localhost:6379/0"
    api_key: str = "dev-key"
    llm_provider: str = "fake"  # fake | openai
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"


settings = Settings()
