"""Copy contacts from Notion into the contacts table. Never changes anything in Notion."""

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from salesintel.models import Contact

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
CHECKBOXES = ("emailed", "followed_up", "replied")


@dataclass
class Row:
    """One Notion row, cleaned up and ready for the database."""

    segment: str
    name: str
    page_id: str
    emails: list[str] = field(default_factory=list)
    contact_method: str = "unknown"
    url: str | None = None
    niche: str | None = None
    sub_niche: str | None = None
    emailed: bool = False
    followed_up: bool = False
    replied: bool = False


@dataclass
class Summary:
    added: int = 0
    updated: int = 0
    skipped: int = 0
    combined: list[str] = field(default_factory=list)


# --- Reading from Notion ---


def load_sources(path: Path) -> list[dict]:
    with path.open("rb") as f:
        return tomllib.load(f)["notion"]


def fetch_pages(data_source_id: str, token: str) -> list[dict]:
    """Download every row of one table. Notion sends at most 100 at a time."""
    headers = {"Authorization": f"Bearer {token}", "Notion-Version": "2025-09-03"}
    url = f"https://api.notion.com/v1/data_sources/{data_source_id}/query"
    pages, body = [], {"page_size": 100}
    with httpx.Client(headers=headers, timeout=30) as client:
        while True:
            data = client.post(url, json=body).raise_for_status().json()
            pages += data["results"]
            if not data["has_more"]:
                return pages
            body["start_cursor"] = data["next_cursor"]


# --- Cleaning ---


def read_property(prop: dict) -> str | bool | None:
    """Turn a Notion property into a plain value."""
    value = prop[prop["type"]]
    if prop["type"] in ("title", "rich_text"):
        value = "".join(part["plain_text"] for part in value)
    elif prop["type"] == "select":
        value = value["name"] if value else None
    return value.strip() or None if isinstance(value, str) else value


def read_emails(text: str | None) -> tuple[list[str], str]:
    """Find the email addresses in a field, and work out how the contact is reached.

    Text without an address, such as "Website contact" or a link, means a contact form.
    """
    emails = list(dict.fromkeys(e.lower() for e in EMAIL.findall(text or "")))
    if emails:
        return emails, "email"
    return [], "contact_form" if text else "unknown"


def parse_page(page: dict, source: dict) -> Row | None:
    """Turn a Notion row into a Row, or None if it has no name or is listed in skip_names."""
    values = {}
    for column, notion_name in source["columns"].items():
        if notion_name not in page["properties"]:
            raise KeyError(f"{source['label']}: Notion has no column called {notion_name!r}")
        values[column] = read_property(page["properties"][notion_name])
    if not values["name"] or values["name"] in source.get("skip_names", []):
        return None
    emails, method = read_emails(values.pop("email"))
    values.setdefault("niche", source.get("niche"))
    return Row(
        segment=source["segment"],
        page_id=page["id"],
        emails=emails,
        contact_method=method,
        **values,
    )


def combine_duplicates(rows: list[Row]) -> tuple[list[Row], list[str]]:
    """Merge rows that share a main email address. The first row's details win."""
    kept: list[Row] = []
    by_email: dict[str, Row] = {}
    combined = []
    for row in rows:
        first = by_email.get(row.emails[0]) if row.emails else None
        if first is None:
            kept.append(row)
            if row.emails:
                by_email[row.emails[0]] = row
            continue
        for box in CHECKBOXES:
            setattr(first, box, getattr(first, box) or getattr(row, box))
        first.emails = list(dict.fromkeys(first.emails + row.emails))
        combined.append(f"{row.name} -> {first.name}")
    return kept, combined


# --- Saving ---


def save(rows: list[Row], session: Session) -> Summary:
    """Add new contacts and update the ones we already have."""
    summary = Summary()
    for row in rows:
        contact = session.scalar(select(Contact).where(Contact.notion_page_id == row.page_id))
        if contact is None and row.emails:
            contact = session.scalar(select(Contact).where(Contact.email == row.emails[0]))
        if contact is None:
            contact = Contact()
            session.add(contact)
            summary.added += 1
        else:
            summary.updated += 1

        contact.notion_page_id = row.page_id
        for column in ("segment", "name", "url", "niche", "sub_niche", *CHECKBOXES):
            setattr(contact, column, getattr(row, column))
        if row.emails:
            contact.email, contact.other_emails = row.emails[0], row.emails[1:]
        # When Notion has no address, keep one found another way, such as in the mailbox.
        if row.emails or not contact.email:
            contact.contact_method = row.contact_method
        session.flush()
    return summary


def import_contacts(sources: list[dict], token: str, session: Session) -> Summary:
    rows, skipped = [], 0
    for source in sources:
        for page in fetch_pages(source["data_source_id"], token):
            row = parse_page(page, source)
            if row:
                rows.append(row)
            else:
                skipped += 1
    rows, combined = combine_duplicates(rows)
    summary = save(rows, session)
    summary.skipped, summary.combined = skipped, combined
    return summary
