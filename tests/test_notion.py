"""The names and addresses here are made up."""

import pytest
from sqlalchemy import func, select

from salesintel.ingest.notion import Row, combine_duplicates, parse_page, read_emails, save
from salesintel.models import Contact

SOURCE = {
    "label": "Test",
    "segment": "youtuber",
    "niche": "Horror",
    "columns": {"name": "Name", "email": "Email", "emailed": "Emailed"},
}


def page(name="Night Tales", email="hi@nighttales.example", emailed=True):
    def text(kind, value):
        return {"type": kind, kind: [{"plain_text": value}] if value else []}

    return {
        "id": "page-1",
        "properties": {
            "Name": text("title", name),
            "Email": text("rich_text", email),
            "Emailed": {"type": "checkbox", "checkbox": emailed},
        },
    }


def row(page_id="p1", name="Acme", emails=("hi@acme.example",), **extra):
    emails = list(emails)
    method = "email" if emails else "unknown"
    return Row("brand", name, page_id, emails, **{"contact_method": method, **extra})


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Hi@Acme.example", (["hi@acme.example"], "email")),
        ("a@x.example or b@x.example", (["a@x.example", "b@x.example"], "email")),
        ("Business: a@x.example.", (["a@x.example"], "email")),
        ("Website contact", ([], "contact_form")),
        ("https://acme.example/contact", ([], "contact_form")),
        (None, ([], "unknown")),
    ],
)
def test_read_emails(text, expected):
    assert read_emails(text) == expected


def test_parse_page():
    result = parse_page(page(), SOURCE)
    assert (result.name, result.niche, result.emailed) == ("Night Tales", "Horror", True)


def test_page_without_name_is_skipped():
    assert parse_page(page(name=""), SOURCE) is None


def test_row_in_skip_names_is_skipped():
    assert parse_page(page(name="Template"), {**SOURCE, "skip_names": ["Template"]}) is None


def test_renamed_notion_column_gives_a_clear_error():
    source = {**SOURCE, "columns": {**SOURCE["columns"], "email": "E-mail"}}
    with pytest.raises(KeyError, match="E-mail"):
        parse_page(page(), source)


def test_same_email_is_combined():
    rows, combined = combine_duplicates([row("p1"), row("p2", name="Acme 2", replied=True)])
    assert len(rows) == 1 and rows[0].replied
    assert combined == ["Acme 2 -> Acme"]


def test_rows_without_email_are_not_combined():
    rows, _ = combine_duplicates([row("p1", emails=()), row("p2", emails=())])
    assert len(rows) == 2


def test_second_import_updates_instead_of_copying(session):
    assert save([row()], session).added == 1
    again = save([row(name="Acme Inc", replied=True)], session)
    assert (again.added, again.updated) == (0, 1)
    assert session.scalar(select(func.count()).select_from(Contact)) == 1
    contact = session.scalar(select(Contact))
    assert contact.name == "Acme Inc" and contact.replied


def test_email_found_elsewhere_is_kept(session):
    save([row(emails=())], session)
    contact = session.scalar(select(Contact))
    contact.email, contact.contact_method = "found@acme.example", "email"
    save([row(emails=())], session)
    assert (contact.email, contact.contact_method) == ("found@acme.example", "email")
