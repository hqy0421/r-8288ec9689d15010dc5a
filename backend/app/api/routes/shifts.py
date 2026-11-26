"""On-call shifts: who gets paged depends on when the incident opened."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Path, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.errors import APIError
from app.db.session import get_db
from app.models import NotificationChannel, OnCallShift, User
from app.schemas.monitoring import ShiftCreate, ShiftOut, ShiftUpdate

router = APIRouter(prefix="/api/shifts", tags=["on-call shifts"])


def _out(shift: OnCallShift) -> ShiftOut:
    return ShiftOut(
        id=shift.id,
        name=shift.name,
        start_time=shift.start_time,
        end_time=shift.end_time,
        timezone=shift.timezone,
        channel_ids=[channel.id for channel in shift.channels],
        created_at=shift.created_at,
    )


def _owned(db: Session, user: User, shift_id: int) -> OnCallShift:
    shift = db.get(OnCallShift, shift_id)
    if shift is None or shift.user_id != user.id:
        raise APIError("not_found", "Shift not found.", 404)
    return shift


def _owned_channels(
    db: Session, user: User, channel_ids: list[int]
) -> list[NotificationChannel]:
    if not channel_ids:
        return []
    channels = db.execute(
        select(NotificationChannel).where(
            NotificationChannel.user_id == user.id,
            NotificationChannel.id.in_(channel_ids),
        )
    ).scalars().all()
    if {channel.id for channel in channels} != set(channel_ids):
        raise APIError("unknown_channel", "A selected channel does not exist.", 422)
    return list(channels)


@router.get("", response_model=list[ShiftOut], summary="List shifts")
def list_shifts(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[ShiftOut]:
    shifts = db.execute(
        select(OnCallShift)
        .where(OnCallShift.user_id == user.id)
        .order_by(OnCallShift.created_at)
    ).scalars().all()
    return [_out(shift) for shift in shifts]


@router.post("", response_model=ShiftOut, status_code=201, summary="Add a shift")
def create_shift(
    payload: ShiftCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ShiftOut:
    shift = OnCallShift(
        user_id=user.id,
        name=payload.name,
        start_time=payload.start_time,
        end_time=payload.end_time,
        timezone=payload.timezone,
        channels=_owned_channels(db, user, payload.channel_ids),
    )
    db.add(shift)
    db.commit()
    db.refresh(shift)
    return _out(shift)


@router.patch("/{shift_id}", response_model=ShiftOut, summary="Update a shift")
def update_shift(
    payload: ShiftUpdate,
    shift_id: int = Path(ge=1),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ShiftOut:
    shift = _owned(db, user, shift_id)
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise APIError("nothing_to_update", "No fields to update.", 400)

    if "channel_ids" in changes:
        shift.channels = _owned_channels(db, user, changes.pop("channel_ids") or [])
    for field, value in changes.items():
        if value is not None:
            setattr(shift, field, value)

    db.commit()
    db.refresh(shift)
    return _out(shift)


@router.delete("/{shift_id}", status_code=204, summary="Delete a shift")
def delete_shift(
    shift_id: int = Path(ge=1),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    db.delete(_owned(db, user, shift_id))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
