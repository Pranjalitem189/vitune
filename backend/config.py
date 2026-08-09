from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Spotify
    spotify_client_id: str = ""
    spotify_client_secret: str = ""
    spotify_redirect_uri: str = "http://127.0.0.1:8000/auth/spotify/callback"

    # Whoop
    whoop_client_id: str = ""
    whoop_client_secret: str = ""
    whoop_redirect_uri: str = "http://127.0.0.1:8000/auth/whoop/callback"

    # App
    secret_key: str = "change-me-in-production"
    database_url: str = "sqlite+aiosqlite:///./vitune.db"
    frontend_url: str = "http://localhost:3000"

    # Polling intervals (seconds)
    spotify_poll_interval: int = 30
    whoop_hr_poll_interval: int = 300


settings = Settings()
