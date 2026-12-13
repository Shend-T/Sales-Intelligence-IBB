"""The emails here are made up."""

from types import SimpleNamespace

import pytest
from imap_tools import MailMessage
from sqlalchemy import select

from salesintel.ingest.mailbox import import_messages, read_body, read_kind, to_message
from salesintel.models import Message

ME = "me@agency.example"


def email(uid="1", body="Hello", **headers):
    fields = {
        "Message-ID": f"<{uid}@mail.example>",
        "Date": "Mon, 02 Nov 2026 10:00:00 +0100",
        "From": "Ann <Ann@Brand.example>",
        "To": ME,
        "Subject": "Re: Sponsorship",
        "Content-Type": "text/plain; charset=utf-8",
        **{name.replace("_", "-"): value for name, value in headers.items()},
    }
    head = "\r\n".join(f"{name}: {value}" for name, value in fields.items() if value is not None)
    msg = MailMessage.from_bytes(f"{head}\r\n\r\n{body}".encode())
    msg.__dict__["uid"] = uid
    return msg


class FakeMailbox:
    """Stands in for the real mailbox and records how it was used."""

    def __init__(self, folders):
        self.folders, self.current, self.downloaded = folders, None, 0
        self.folder = SimpleNamespace(set=self.open)

    def open(self, name, readonly=False):
        assert readonly, "folders must be opened read-only"
        self.current = name

    def fetch(self, criteria="ALL", headers_only=False, mark_seen=True, bulk=False):
        assert mark_seen is False, "emails must not be marked as read"
        for msg in self.folders[self.current]:
            if headers_only:
                yield msg
            elif msg.uid in str(criteria).replace(")", "").split()[-1].split(","):
                self.downloaded += 1
                yield msg


def test_received_email():
    message = to_message(
        email(In_Reply_To="<a@x>", References="<a@x>\r\n <b@x>", Cc="Bob@Brand.example"),
        "INBOX",
        ME,
    )
    assert (message.direction, message.kind) == ("received", "normal")
    assert message.from_email == "ann@brand.example"
    assert message.to_emails == [ME, "bob@brand.example"]
    assert message.in_reply_to == "<a@x>"
    assert message.reference_ids == ["<a@x>", "<b@x>"]
    assert message.sent_at.isoformat() == "2026-11-02T10:00:00+01:00"


@pytest.mark.parametrize(("folder", "sender"), [("INBOX.Sent", "alias@agency.example"), ("INBOX", ME)])
def test_sent_email(folder, sender):
    assert to_message(email(From=sender), folder, ME).direction == "sent"


@pytest.mark.parametrize(
    ("headers", "kind"),
    [
        ({}, "normal"),
        ({"Auto_Submitted": "no"}, "normal"),
        ({"From": "MAILER-DAEMON@mail.example"}, "bounce"),
        ({"X_Failed_Recipients": "ann@brand.example"}, "bounce"),
        ({"Auto_Submitted": "auto-replied (vacation)"}, "auto_reply"),
        ({"List_Unsubscribe": "<https://news.example>"}, "bulk"),
    ],
)
def test_read_kind(headers, kind):
    assert read_kind(email(**headers)) == kind


def test_html_only_email_becomes_text():
    html = "<html><head><style>p {color: red}</style></head><p>Hi Shend</p><p>Yes!</p></html>"
    body = read_body(email(body=html, Content_Type="text/html; charset=utf-8"))
    assert body.split() == ["Hi", "Shend", "Yes!"]


def test_characters_postgres_rejects_are_removed():
    assert read_body(email(body="a\x00b")) == "ab"


def test_broken_date_uses_the_received_time():
    received = "from x by y; Tue, 03 Nov 2026 09:00:00 +0000"
    message = to_message(email(Date="nonsense", Received=received), "INBOX", ME)
    assert message.sent_at.day == 3
    assert to_message(email(Date=None), "INBOX", ME) is None


def test_import_skips_copies_and_saved_emails(session):
    box = FakeMailbox({
        "INBOX.Sent": [email("1", From=ME, To="ann@brand.example")],
        "INBOX": [email("2"), email("1", From=ME), email("3", Message_ID=None)],
    })
    folders = ["INBOX.Sent", "INBOX"]
    first = import_messages(box, folders, ME, session)
    assert dict(first.added) == {"INBOX.Sent": 1, "INBOX": 2}
    assert len(session.scalars(select(Message)).all()) == 3

    box.downloaded = 0
    second = import_messages(box, folders, ME, session)
    assert (second.added.total(), second.already_saved, box.downloaded) == (0, 4, 0)
