"""On-call shifts: routing alerts to the shift that owns the moment.

Delivery is dry-run, so a "delivered" counter increment stands in for a sent
message. Windows in the API tests are computed relative to *now* with an
hour of margin, so the suite is safe to run at any wall-clock time.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone, time

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db.base import utcnow
from app.db.session import SessionLocal
from app.models import Incident, IncidentStatus, NotificationChannel, OnCallShift, User
from tests.conftest import DEMO_BASE, PASSWORD


def make_channel(client: TestClient, name: str, **overrides) -> dict:
    body = {
        "name": name,
        "type": "webhook",
        "config": {"url": f"{DEMO_BASE}/demo/hook"},
    }
    body.update(overrides)
    response = client.post("/api/channels", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def make_shift(client: TestClient, name: str, start: str, end: str, channel_ids: list[int]) -> dict:
    response = client.post(
        "/api/shifts",
        json={
            "name": name,
            "start_time": start,
            "end_time": end,
            "timezone": "UTC",
            "channel_ids": channel_ids,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def window_covering_now() -> tuple[str, str]:
    now = datetime.now(timezone.utc)
    return (
        (now - timedelta(hours=1)).strftime("%H:%M"),
        (now + timedelta(hours=1)).strftime("%H:%M"),
    )


def window_away_from_now() -> tuple[str, str]:
    now = datetime.now(timezone.utc)
    return (
        (now + timedelta(hours=2)).strftime("%H:%M"),
        (now + timedelta(hours=3)).strftime("%H:%M"),
    )


def delivered(channel_id: int) -> int:
    with SessionLocal() as db:
        return db.get(NotificationChannel, channel_id).delivered_count


def open_incident(client: TestClient, monitor_id: int) -> None:
    assert client.post(f"/api/monitors/{monitor_id}/check").status_code == 200


def recover(client: TestClient, monitor_id: int) -> None:
    client.patch(f"/api/monitors/{monitor_id}", json={"url": f"{DEMO_BASE}/demo/healthy"})
    assert client.post(f"/api/monitors/{monitor_id}/check").status_code == 200


def recorded_channel_ids() -> list[int] | None:
    with SessionLocal() as db:
        incident = db.execute(select(Incident)).scalar_one()
        return incident.alert_channel_ids


# -- the window itself -------------------------------------------------------


def shift(start: tuple[int, int], end: tuple[int, int], tz: str = "UTC") -> OnCallShift:
    return OnCallShift(
        name="t", start_time=time(*start), end_time=time(*end), timezone=tz
    )


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 1, 1, hour, minute, tzinfo=timezone.utc)


def test_the_window_is_half_open_and_the_boundary_belongs_to_the_incoming_shift() -> None:
    day = shift((8, 0), (20, 0))
    assert not day.covers(at(7, 59))
    assert day.covers(at(8, 0))      # handover minute: the new shift owns it
    assert day.covers(at(19, 59))
    assert not day.covers(at(20, 0))  # and the old shift's last minute is over


def test_an_overnight_window_spans_midnight() -> None:
    night = shift((20, 0), (8, 0))
    assert night.covers(at(20, 0))
    assert night.covers(at(23, 59))
    assert night.covers(at(0, 0))
    assert night.covers(at(7, 59))
    assert not night.covers(at(8, 0))
    assert not night.covers(at(12, 0))


def test_equal_start_and_end_covers_the_whole_day() -> None:
    always = shift((0, 0), (0, 0))
    assert all(always.covers(at(hour)) for hour in range(24))


def test_the_window_is_read_in_the_shifts_own_timezone() -> None:
    day_in_shanghai = shift((8, 0), (20, 0), tz="Asia/Shanghai")
    assert day_in_shanghai.covers(at(0, 0))       # 08:00 in Shanghai: on duty
    assert day_in_shanghai.covers(at(11, 59))     # 19:59
    assert not day_in_shanghai.covers(at(12, 0))  # 20:00: handed over


def test_a_naive_moment_is_read_as_utc() -> None:
    """SQLite returns naive datetimes; they are UTC, not local time."""
    day = shift((8, 0), (20, 0))
    assert day.covers(datetime(2026, 1, 1, 8, 0))
    assert not day.covers(datetime(2026, 1, 1, 7, 59))


# -- managing shifts ---------------------------------------------------------


def test_shift_crud(auth_client: TestClient) -> None:
    channel = make_channel(auth_client, "Ops")
    created = auth_client.post(
        "/api/shifts",
        json={
            "name": "Day",
            "start_time": "08:00",
            "end_time": "20:00",
            "timezone": "Europe/Berlin",
            "channel_ids": [channel["id"]],
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["start_time"] == "08:00"
    assert body["end_time"] == "20:00"
    assert body["timezone"] == "Europe/Berlin"
    assert body["channel_ids"] == [channel["id"]]

    assert [s["name"] for s in auth_client.get("/api/shifts").json()] == ["Day"]

    patched = auth_client.patch(
        f"/api/shifts/{body['id']}", json={"end_time": "21:30", "channel_ids": []}
    )
    assert patched.status_code == 200
    assert patched.json()["end_time"] == "21:30"
    assert patched.json()["channel_ids"] == []

    assert auth_client.delete(f"/api/shifts/{body['id']}").status_code == 204
    assert auth_client.get("/api/shifts").json() == []


def test_a_shift_rejects_an_unknown_timezone(auth_client: TestClient) -> None:
    response = auth_client.post(
        "/api/shifts",
        json={"name": "Mars", "start_time": "08:00", "end_time": "20:00",
              "timezone": "Mars/Olympus"},
    )
    assert response.status_code == 422


def test_a_shift_only_takes_its_owners_channels(auth_client: TestClient) -> None:
    channel = make_channel(auth_client, "Mine")
    auth_client.post("/api/auth/logout")
    auth_client.cookies.clear()
    auth_client.post(
        "/api/auth/register", json={"email": "other@example.com", "password": PASSWORD}
    )

    stolen = auth_client.post(
        "/api/shifts",
        json={"name": "Day", "start_time": "08:00", "end_time": "20:00",
              "channel_ids": [channel["id"]]},
    )
    assert stolen.status_code == 422

    # And someone else's shift is invisible: 404, never 403.
    own = make_shift(auth_client, "Day", "08:00", "20:00", [])
    auth_client.post("/api/auth/logout")
    auth_client.cookies.clear()
    auth_client.post(
        "/api/auth/login", json={"email": "dev@example.com", "password": PASSWORD}
    )
    assert auth_client.get("/api/shifts").json() == []
    assert auth_client.patch(f"/api/shifts/{own['id']}", json={"name": "x"}).status_code == 404
    assert auth_client.delete(f"/api/shifts/{own['id']}").status_code == 404


def test_a_channel_can_be_marked_as_fallback(auth_client: TestClient) -> None:
    channel = make_channel(auth_client, "Spare", is_fallback=True)
    assert channel["is_fallback"] is True

    updated = auth_client.patch(
        f"/api/channels/{channel['id']}", json={"is_fallback": False}
    )
    assert updated.status_code == 200
    assert updated.json()["is_fallback"] is False


# -- routing -----------------------------------------------------------------


def test_the_down_alert_goes_to_the_shift_on_duty(
    auth_client: TestClient, make_monitor
) -> None:
    day = make_channel(auth_client, "Day hook")
    night = make_channel(auth_client, "Night hook")
    spare = make_channel(auth_client, "Spare", is_fallback=True)
    make_shift(auth_client, "Day", *window_covering_now(), [day["id"]])
    make_shift(auth_client, "Night", *window_away_from_now(), [night["id"]])

    monitor = make_monitor("/demo/error", failure_threshold=1)
    open_incident(auth_client, monitor["id"])

    assert delivered(day["id"]) == 1
    assert delivered(night["id"]) == 0
    assert delivered(spare["id"]) == 0
    assert recorded_channel_ids() == [day["id"]]


def test_repeated_failures_never_change_who_took_over(
    auth_client: TestClient, make_monitor
) -> None:
    day = make_channel(auth_client, "Day hook")
    shift = make_shift(auth_client, "Day", *window_covering_now(), [day["id"]])

    monitor = make_monitor("/demo/error", failure_threshold=2)
    open_incident(auth_client, monitor["id"])  # below threshold: no incident yet
    open_incident(auth_client, monitor["id"])  # opens here
    assert recorded_channel_ids() == [day["id"]]

    # The rotation is reconfigured mid-incident and more failures arrive:
    # the handover target is already decided and does not move.
    auth_client.delete(f"/api/shifts/{shift['id']}")
    open_incident(auth_client, monitor["id"])
    open_incident(auth_client, monitor["id"])

    assert recorded_channel_ids() == [day["id"]]
    assert delivered(day["id"]) == 1


def test_the_recovery_goes_to_who_was_alerted_even_after_the_handover(
    auth_client: TestClient, make_monitor
) -> None:
    day = make_channel(auth_client, "Day hook")
    night = make_channel(auth_client, "Night hook")
    spare = make_channel(auth_client, "Spare", is_fallback=True)
    day_shift = make_shift(auth_client, "Day", *window_covering_now(), [day["id"]])
    night_shift = make_shift(auth_client, "Night", *window_away_from_now(), [night["id"]])

    monitor = make_monitor("/demo/error", failure_threshold=1)
    open_incident(auth_client, monitor["id"])
    assert recorded_channel_ids() == [day["id"]]

    # The rotation moved on — the shifts are gone entirely by recovery time.
    # A naive re-evaluation would now broadcast to everyone; the recovery
    # must instead follow the recorded handover.
    auth_client.delete(f"/api/shifts/{day_shift['id']}")
    auth_client.delete(f"/api/shifts/{night_shift['id']}")
    recover(auth_client, monitor["id"])

    assert delivered(day["id"]) == 2
    assert delivered(night["id"]) == 0
    assert delivered(spare["id"]) == 0


def test_the_recovery_skips_channels_disabled_since_the_open(
    auth_client: TestClient, make_monitor
) -> None:
    primary = make_channel(auth_client, "Primary")
    secondary = make_channel(auth_client, "Secondary")
    make_shift(auth_client, "Day", *window_covering_now(), [primary["id"], secondary["id"]])

    monitor = make_monitor("/demo/error", failure_threshold=1)
    open_incident(auth_client, monitor["id"])
    assert recorded_channel_ids() == [primary["id"], secondary["id"]]

    auth_client.patch(f"/api/channels/{secondary['id']}", json={"enabled": False})
    recover(auth_client, monitor["id"])

    assert delivered(primary["id"]) == 2
    assert delivered(secondary["id"]) == 1  # the down alert only


def test_a_gap_in_coverage_uses_the_fallback_channels(
    auth_client: TestClient, make_monitor
) -> None:
    day = make_channel(auth_client, "Day hook")
    spare = make_channel(auth_client, "Spare", is_fallback=True)
    retired = make_channel(auth_client, "Retired", is_fallback=True, enabled=False)
    make_shift(auth_client, "Day", *window_away_from_now(), [day["id"]])

    monitor = make_monitor("/demo/error", failure_threshold=1)
    open_incident(auth_client, monitor["id"])

    # Nobody is on duty: the fallback steps in — unless it is disabled, the
    # old deactivation rule applies to fallbacks too.
    assert delivered(day["id"]) == 0
    assert delivered(spare["id"]) == 1
    assert delivered(retired["id"]) == 0
    assert recorded_channel_ids() == [spare["id"]]


def test_an_account_without_shifts_keeps_the_old_broadcast(
    auth_client: TestClient, make_monitor
) -> None:
    first = make_channel(auth_client, "One")
    second = make_channel(auth_client, "Two")
    disabled = make_channel(auth_client, "Off", enabled=False)

    monitor = make_monitor("/demo/error", failure_threshold=1)
    open_incident(auth_client, monitor["id"])
    recover(auth_client, monitor["id"])

    assert delivered(first["id"]) == 2
    assert delivered(second["id"]) == 2
    assert delivered(disabled["id"]) == 0


def test_a_recovery_for_a_pre_routing_incident_broadcasts(
    auth_client: TestClient, make_monitor
) -> None:
    """Incidents opened before shift routing have no recorded handover; their
    recovery follows the old rules and reaches every enabled channel."""
    first = make_channel(auth_client, "One")
    second = make_channel(auth_client, "Two")
    monitor = make_monitor("/demo/healthy")

    with SessionLocal() as db:
        user = db.execute(select(User)).scalar_one()
        db.add(
            Incident(
                monitor_id=monitor["id"],
                user_id=user.id,
                status=IncidentStatus.OPEN,
                reason="Opened before shift routing existed",
                failure_count=3,
                started_at=utcnow(),
            )
        )
        db.commit()

    assert auth_client.post(f"/api/monitors/{monitor['id']}/check").status_code == 200
    with SessionLocal() as db:
        incident = db.execute(select(Incident)).scalar_one()
        assert incident.status == IncidentStatus.RESOLVED
        assert incident.alert_channel_ids is None

    assert delivered(first["id"]) == 1
    assert delivered(second["id"]) == 1
