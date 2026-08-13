from datetime import datetime, timezone

import pytest

import ytel_sync
from ytel_sync import next_scheduled_run


def test_next_run_is_three_am_phoenix_same_day_before_schedule():
    now = datetime(2026, 8, 11, 9, 0, tzinfo=timezone.utc)  # 02:00 Phoenix
    scheduled = next_scheduled_run(now)
    assert scheduled.isoformat() == "2026-08-11T03:00:00-07:00"


def test_next_run_moves_to_tomorrow_after_schedule():
    now = datetime(2026, 8, 11, 11, 0, tzinfo=timezone.utc)  # 04:00 Phoenix
    scheduled = next_scheduled_run(now)
    assert scheduled.isoformat() == "2026-08-12T03:00:00-07:00"


def test_scheduled_mode_runs_catch_up_before_waiting(monkeypatch):
    events = []

    monkeypatch.setattr(ytel_sync, "run_sync", lambda: events.append("sync"))

    def stop_at_first_sleep(_seconds):
        events.append("sleep")
        raise RuntimeError("stop test loop")

    monkeypatch.setattr(ytel_sync.time, "sleep", stop_at_first_sleep)

    with pytest.raises(RuntimeError, match="stop test loop"):
        ytel_sync.run_scheduled()

    assert events == ["sync", "sleep"]
