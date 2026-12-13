"""The `salesintel` command."""

import typer
from imap_tools import MailBox
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from salesintel.config import PROJECT_DIR, settings
from salesintel.ingest import mailbox, notion

app = typer.Typer(no_args_is_help=True, help="Sales intelligence for outreach emails.")
ingest = typer.Typer(no_args_is_help=True, help="Bring data in.")
app.add_typer(ingest, name="ingest")


@ingest.command("notion")
def ingest_notion() -> None:
    """Copy contacts from Notion. Safe to run again at any time."""
    path = PROJECT_DIR / "config" / "sources.toml"
    if not settings.notion_token:
        raise typer.BadParameter("NOTION_TOKEN is empty in .env")
    if not path.exists():
        raise typer.BadParameter("config/sources.toml is missing, see sources.example.toml")

    # begin() saves everything at the end, or nothing at all if something fails.
    with Session(create_engine(settings.database_url)) as session, session.begin():
        summary = notion.import_contacts(
            notion.load_sources(path), settings.notion_token, session
        )
    typer.echo(f"Added {summary.added}, updated {summary.updated} contacts.")
    if summary.skipped:
        typer.echo(f"Skipped {summary.skipped} rows with no name or listed in skip_names.")
    for pair in summary.combined:
        typer.echo(f"Combined (same email): {pair}")


@ingest.command("email")
def ingest_email() -> None:
    """Copy new emails from the mailbox, without changing anything in it."""
    if not (settings.imap_user and settings.imap_password):
        raise typer.BadParameter("IMAP_USER or IMAP_PASSWORD is empty in .env")

    login = MailBox(settings.imap_host, timeout=60).login(
        settings.imap_user, settings.imap_password, initial_folder=None
    )
    with login as box, Session(create_engine(settings.database_url)) as session, session.begin():
        summary = mailbox.import_messages(
            box, settings.imap_folders, settings.imap_user, session
        )
    for folder in settings.imap_folders:
        typer.echo(f"{folder}: {summary.added[folder]} new emails")
    typer.echo(f"Already saved: {summary.already_saved}")
    if summary.undated:
        typer.echo(f"Skipped {summary.undated} emails with no date.")
