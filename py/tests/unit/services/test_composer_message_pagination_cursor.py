"""Unit tests for the composer message-pagination cursor codec.

The DB query path (get_chat_messages_page / get_user_chats_version) needs a live
Postgres and is validated on staging. Here we pin the PURE cursor codec, which is
where the subtle bugs live: the composite '<created_at_iso>|<id>' format must
round-trip exactly (so a page boundary between two same-timestamp messages can't
drop/duplicate a row) and must reject malformed input rather than mis-parse it.
"""
import uuid
from datetime import datetime, timezone

import pytest

from app.models.composer_chat_message import ComposerChatMessage
from app.services.composer.composer_service import ComposerService


def _msg(created_at: datetime, mid: uuid.UUID) -> ComposerChatMessage:
    # SQLAlchemy models are instantiable in-memory (no session needed).
    return ComposerChatMessage(id=mid, created_at=created_at)


def test_cursor_round_trips():
    mid = uuid.uuid4()
    ts = datetime(2026, 6, 23, 12, 30, 45, 123456, tzinfo=timezone.utc)
    cursor = ComposerService._encode_message_cursor(_msg(ts, mid))
    parsed_ts, parsed_id = ComposerService._decode_message_cursor(cursor)
    assert parsed_ts == ts
    assert parsed_id == mid


def test_cursor_carries_both_components():
    mid = uuid.uuid4()
    ts = datetime(2026, 1, 1, tzinfo=timezone.utc)
    cursor = ComposerService._encode_message_cursor(_msg(ts, mid))
    assert "|" in cursor
    assert str(mid) in cursor
    assert ts.isoformat() in cursor


def test_two_same_timestamp_messages_get_distinct_cursors():
    # The exact case the composite cursor exists for: identical created_at,
    # different ids must yield different (and correctly-parsing) cursors.
    ts = datetime(2026, 3, 1, 9, 0, 0, tzinfo=timezone.utc)
    a, b = uuid.uuid4(), uuid.uuid4()
    ca = ComposerService._encode_message_cursor(_msg(ts, a))
    cb = ComposerService._encode_message_cursor(_msg(ts, b))
    assert ca != cb
    assert ComposerService._decode_message_cursor(ca) == (ts, a)
    assert ComposerService._decode_message_cursor(cb) == (ts, b)


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "no-separator",
        "|",
        "2026-01-01T00:00:00+00:00|",          # missing id
        "|" + str(uuid.uuid4()),               # missing timestamp
        "not-a-date|not-a-uuid",
        "2026-01-01T00:00:00+00:00|not-a-uuid",  # good ts, bad id
    ],
)
def test_decode_rejects_malformed(bad):
    with pytest.raises(ValueError):
        ComposerService._decode_message_cursor(bad)
