from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    raw_data_dir: Path = Path("data/raw")
    processed_data_dir: Path = Path("data/processed")
    db_path: Path = Path("data/orders.db")

    default_currency: str = "USD"
    # Not sourced from env — treated as app constants.
    currency_rates: dict[str, float] = {"EUR": 1.1, "USD": 1.0}

    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"

    # Ollama local LLM — set LLM_MODEL to switch models (e.g. mistral, codellama).
    # Set OLLAMA_HOST env var to override the default http://localhost:11434.
    llm_provider: str = "ollama"
    llm_model: str = "llama3"

    api_host: str = "0.0.0.0"
    api_port: int = 8000


settings = Settings()
