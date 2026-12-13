"""Copy emails from the mailbox into the messages table. Never changes the mailbox."""

import hashlib
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

from bs4 import BeautifulSoup
from imap_tools import AND, BaseMailBox, MailMessage
from sqlalchemy import select
from sqlalchemy.orm import Session

from salesintel.models import Message

BATCH = 50
MESSAGE_ID = re.compile(r"<[^<>\s]+>")


@dataclass
class Summary:
    added: Counter = field(default_factory=Counter)  # new emails per folder
    already_saved: int = 0
    undated: int = 0


# --- Reading one email ---


def header(msg: MailMessage, name: str) -> str:
    return str(msg.obj.get(name, ""))


def read_message_id(msg: MailMessage) -> str:
    """The email's unique ID. A few emails have none, so build one from the other headers."""
    found = MESSAGE_ID.search(header(msg, "Message-ID"))
    if found:
        return found.group()
    parts = "|".join(header(msg, name) for name in ("Date", "From", "To", "Subject"))
    return f"<{hashlib.sha256(parts.encode('utf-8', 'replace')).hexdigest()}@no-id>"


def read_date(msg: MailMessage) -> datetime | None:
    """When it was sent, or when our server received it if the Date header is unusable."""
    received = header(msg, "Received").rpartition(";")[2]
    for value in (header(msg, "Date"), received):
        try:
            date = parsedate_to_datetime(value.strip())
        except ValueError:
            continue
        return date if date.tzinfo else date.replace(tzinfo=UTC)
    return None


def read_body(msg: MailMessage) -> str | None:
    """The plain text, or the HTML version turned into text."""
    body = msg.text
    if not body.strip() and msg.html:
        soup = BeautifulSoup(msg.html, "html.parser")
        for tag in soup(["style", "script", "head"]):
            tag.decompose()
        body = soup.get_text("\n")
    return clean(body)


def clean(text: str) -> str | None:
    """Remove characters Postgres cannot store."""
    return text.replace("\x00", "").encode("utf-8", "replace").decode().strip() or None


def read_kind(msg: MailMessage) -> str:
    """Tell real emails from bounces, automatic replies and newsletters."""
    sender = msg.from_.lower()
    auto_submitted = header(msg, "Auto-Submitted").lower()
    if (
        sender.startswith(("mailer-daemon@", "postmaster@"))
        or header(msg, "X-Failed-Recipients")
        or "delivery-status" in header(msg, "Content-Type").lower()
    ):
        return "bounce"
    if (
        auto_submitted.startswith("auto-replied")
        or header(msg, "X-Autoreply")
        or header(msg, "X-Autorespond")
        or header(msg, "Precedence").lower() == "auto_reply"
    ):
        return "auto_reply"
    if (
        header(msg, "List-Unsubscribe")
        or header(msg, "List-Id")
        or header(msg, "Precedence").lower() in ("bulk", "list", "junk")
        or auto_submitted.startswith("auto-generated")
    ):
        return "bulk"
    return "normal"


def to_message(msg: MailMessage, folder: str, my_email: str) -> Message | None:
    """Turn a downloaded email into a database row, or None if it has no date at all."""
    sent_at = read_date(msg)
    if sent_at is None:
        return None
    sent = folder.lower().endswith("sent") or msg.from_.lower() == my_email.lower()
    replied_to = MESSAGE_ID.search(header(msg, "In-Reply-To"))
    return Message(
        message_id=read_message_id(msg),
        in_reply_to=replied_to.group() if replied_to else None,
        reference_ids=MESSAGE_ID.findall(header(msg, "References")),
        direction="sent" if sent else "received",
        kind="normal" if sent else read_kind(msg),
        sent_at=sent_at,
        from_email=msg.from_.lower(),
        to_emails=[address.lower() for address in msg.to + msg.cc],
        subject=clean(msg.subject),
        body=read_body(msg),
        folder=folder,
    )


# --- Reading the mailbox ---


def import_messages(
    mailbox: BaseMailBox, folders: list[str], my_email: str, session: Session
) -> Summary:
    """Save every email that is not in the database yet."""
    summary = Summary()
    saved = set(session.scalars(select(Message.message_id)))
    for folder in folders:
        mailbox.folder.set(folder, readonly=True)

        new_uids = []
        for msg in mailbox.fetch(headers_only=True, mark_seen=False, bulk=500):
            message_id = read_message_id(msg)
            if message_id in saved:
                summary.already_saved += 1
            else:
                saved.add(message_id)
                new_uids.append(msg.uid)

        for start in range(0, len(new_uids), BATCH):
            batch = AND(uid=new_uids[start : start + BATCH])
            for msg in mailbox.fetch(batch, mark_seen=False, bulk=True):
                message = to_message(msg, folder, my_email)
                if message is None:
                    summary.undated += 1
                    continue
                session.add(message)
                summary.added[folder] += 1
        session.flush()
    return summary
