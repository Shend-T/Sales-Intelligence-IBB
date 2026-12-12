"""The `salesintel` command."""

import typer
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from salesintel.config import PROJECT_DIR, settings
from salesintel.ingest import notion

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
    if summary.unnamed:
        typer.echo(f"Skipped {summary.unnamed} rows with no name.")
    for pair in summary.combined:
        typer.echo(f"Combined (same email): {pair}")
