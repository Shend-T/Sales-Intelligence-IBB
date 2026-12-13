"""The database tables. Each class is a table and each attribute is a column."""

from datetime import datetime

from sqlalchemy import ARRAY, CheckConstraint, DateTime, ForeignKey, Text, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    # Text columns have no length limit, and every time is stored with its time zone.
    type_annotation_map = {
        str: Text,
        list[str]: ARRAY(Text),
        datetime: DateTime(timezone=True),
    }


class Contact(Base):
    """A brand or YouTuber from Notion tables."""

    __tablename__ = "contacts"
    __table_args__ = (
        CheckConstraint("segment IN ('brand', 'youtuber')", name="contacts_segment_check"),
        CheckConstraint("email = lower(email)", name="contacts_email_lowercase_check"),
        CheckConstraint(
            "contact_method IN ('email', 'contact_form', 'unknown')",
            name="contacts_contact_method_check",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    segment: Mapped[str]
    name: Mapped[str]
    email: Mapped[str | None] = mapped_column(unique=True)
    other_emails: Mapped[list[str]] = mapped_column(server_default="{}")
    contact_method: Mapped[str] = mapped_column(server_default="unknown")
    url: Mapped[str | None]  # website or YouTube channel
    niche: Mapped[str | None]
    sub_niche: Mapped[str | None]

    # Notion checkboxes
    emailed: Mapped[bool] = mapped_column(server_default="false")
    followed_up: Mapped[bool] = mapped_column(server_default="false")
    replied: Mapped[bool] = mapped_column(server_default="false")

    notion_page_id: Mapped[str | None] = mapped_column(unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    messages: Mapped[list["Message"]] = relationship(back_populates="contact")


class Message(Base):
    """One email, sent or received."""

    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint("direction IN ('sent', 'received')", name="messages_direction_check"),
        CheckConstraint(
            "kind IN ('normal', 'bounce', 'auto_reply', 'bulk')", name="messages_kind_check"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # Empty until the email has been matched to a contact
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("contacts.id"), index=True)

    direction: Mapped[str]
    kind: Mapped[str] = mapped_column(server_default="normal")  # only "normal" is a real reply
    sent_at: Mapped[datetime] = mapped_column(index=True)
    from_email: Mapped[str]
    to_emails: Mapped[list[str]]
    subject: Mapped[str | None]
    body: Mapped[str | None]

    # Every email carries a unique ID, and replies name the IDs they answer.
    # These stop duplicates and let us rebuild conversations.
    message_id: Mapped[str] = mapped_column(unique=True)
    in_reply_to: Mapped[str | None]
    reference_ids: Mapped[list[str]] = mapped_column(server_default="{}")

    folder: Mapped[str | None]  # mailbox folder it came from
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    contact: Mapped[Contact | None] = relationship(back_populates="messages")
