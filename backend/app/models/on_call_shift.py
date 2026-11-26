"""On-call rotation: named shifts with explicit handover windows.

A shift owns the alerts for incidents that open inside its window. Windows
are wall-clock times in the shift's own timezone and are half-open —
``[start, end)`` — so the boundary minute belongs to the *incoming* shift.
A window whose end is before its start spans midnight (the night shift),
and a window whose start equals its end covers the whole day.
"""

from __future__ import annotations

from datetime import datetime, time, timezone
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from sqlalchemy import Column, ForeignKey, String, Table, Time
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.notification_channel import NotificationChannel
    from app.models.user import User

shift_channels = Table(
    "shift_channels",
    Base.metadata,
    Column(
        "shift_id",
        ForeignKey("on_call_shifts.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "channel_id",
        ForeignKey("notification_channels.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class OnCallShift(Base, TimestampMixin):
    __tablename__ = "on_call_shifts"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)

    name: Mapped[str] = mapped_column(String(64))
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)
    timezone: Mapped[str] = mapped_column(String(64), default="UTC")

    user: Mapped["User"] = relationship(back_populates="shifts")
    channels: Mapped[list["NotificationChannel"]] = relationship(
        secondary=shift_channels, lazy="selectin"
    )

    def covers(self, moment: datetime) -> bool:
        """Whether this shift is on duty at ``moment`` (a UTC instant)."""
        if moment.tzinfo is None:
            # SQLite returns naive datetimes that are UTC.
            moment = moment.replace(tzinfo=timezone.utc)
        try:
            local = moment.astimezone(ZoneInfo(self.timezone)).time()
        except Exception:  # noqa: BLE001 - a broken zone must not silence alerting
            local = moment.astimezone(timezone.utc).time()

        start, end = self.start_time, self.end_time
        if start == end:
            return True
        if start < end:
            return start <= local < end
        return local >= start or local < end
