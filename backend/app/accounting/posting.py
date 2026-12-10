import uuid

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.accounting.models import EntryStatus, JournalEntry


def post_entry(session: Session, entry_id: uuid.UUID, posted_by: uuid.UUID) -> JournalEntry:
    """Post within the caller's transaction; authorization belongs to the future API layer.

    PostgreSQL validates balance, allocates numbers, timestamps and locks the entry.
    No commit here: posting and related application work must succeed together.
    """
    session.flush()
    entry = session.scalars(
        update(JournalEntry)
        .where(JournalEntry.id == entry_id, JournalEntry.status == EntryStatus.DRAFT)
        .values(status=EntryStatus.POSTED, posted_by=posted_by)
        .returning(JournalEntry)
        .execution_options(populate_existing=True)
    ).one_or_none()
    if entry is None:
        raise ValueError("Journal entry does not exist or is already posted")
    return entry
