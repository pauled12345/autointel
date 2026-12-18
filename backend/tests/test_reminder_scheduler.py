"""The in-process maintenance reminder loop (services/reminder_scheduler.py)."""

import threading

import pytest

import main
from services import reminder_scheduler
from utils.config import settings


@pytest.fixture(autouse=True)
def _always_stopped():
    yield
    reminder_scheduler.stop()


def _count_runs(monkeypatch, *, fail_first: bool = False) -> tuple[list, threading.Event]:
    runs: list[int] = []
    twice = threading.Event()

    def fake_run_once():
        runs.append(1)
        if len(runs) >= 2:
            twice.set()
        if fail_first and len(runs) == 1:
            raise RuntimeError("database asleep")
        return 0

    monkeypatch.setattr(reminder_scheduler, "run_once", fake_run_once)
    return runs, twice


def test_zero_interval_turns_it_off(monkeypatch):
    runs, _ = _count_runs(monkeypatch)
    assert reminder_scheduler.start(0, first_delay_s=0) is False
    assert runs == []


def test_runs_repeatedly_and_survives_a_failed_run(monkeypatch):
    runs, twice = _count_runs(monkeypatch, fail_first=True)
    # 0.01 s interval: the loop must keep going after the first run raises.
    assert reminder_scheduler.start(0.01 / 3600, first_delay_s=0) is True
    assert twice.wait(5), "the loop stopped after a failed run"


def test_starts_only_once(monkeypatch):
    _count_runs(monkeypatch)
    assert reminder_scheduler.start(1, first_delay_s=60) is True
    assert reminder_scheduler.start(1, first_delay_s=60) is False


def test_stop_ends_the_loop_before_the_first_run(monkeypatch):
    runs, _ = _count_runs(monkeypatch)
    reminder_scheduler.start(1, first_delay_s=60)
    reminder_scheduler.stop()
    assert runs == []
    assert reminder_scheduler._thread is None


def test_app_startup_starts_it_with_the_configured_interval(monkeypatch):
    started = []
    monkeypatch.setattr(settings, "maintenance_reminder_interval_hours", 6.0)
    monkeypatch.setattr(reminder_scheduler, "start", lambda hours, **kw: started.append(hours) or True)
    main.start_reminders()
    assert started == [6.0]
