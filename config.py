"""Configuration for the Agentic AI Customer Support decision system."""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parent
DATA_DIR = PROJECT_ROOT / "data"


class Settings(BaseSettings):
    """Application settings."""

    model_config = SettingsConfigDict(env_file=".env", case_sensitive=False)

    confidence_threshold: float = 0.45
    api_host: str = "127.0.0.1"
    api_port: int = 8000


settings = Settings()
