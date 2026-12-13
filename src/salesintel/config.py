"""Settings, read from the .env file in the project folder."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_DIR / ".env", extra="ignore")

    database_url: str
    notion_token: str = ""

    imap_host: str = "imap.hostinger.com"
    imap_user: str = ""
    imap_password: str = ""
    # Sent comes first, so an email you also copied to yourself is saved as sent.
    imap_folders: list[str] = ["INBOX.Sent", "INBOX", "INBOX.Leads"]


settings = Settings()
