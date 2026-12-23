import os
from pathlib import Path
from typing import Generator

import pytest

import health as _health_mod
import integrations.vestaboard as vestaboard
import quiet as _quiet_mod


@pytest.fixture
def sydney_midnight(monkeypatch: pytest.MonkeyPatch) -> None:
  """Freeze the host on Sep 20 UTC when the scheduler is already on Sep 21."""
  from datetime import datetime, timezone
  from zoneinfo import ZoneInfo

  import config as _config_mod

  class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
      instant = cls(2026, 9, 20, 14, 30, tzinfo=timezone.utc)
      return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)

  monkeypatch.setattr(_config_mod, 'datetime', Clock)
  monkeypatch.setattr(_config_mod, 'get_timezone', lambda: ZoneInfo('Australia/Sydney'))


@pytest.fixture(autouse=True)
def reset_vestaboard_model() -> Generator[None, None, None]:
  """Reset the active board model to NOTE before every test."""
  original = vestaboard.model
  yield
  vestaboard.model = original


@pytest.fixture(autouse=True)
def _isolate_health_log(tmp_path: Path) -> None:
  """Point the health log at a temp directory for every test.

  Lives here rather than in tests/core/ so it covers the whole suite: health
  state persists through data/health.jsonl, so without this a test that records
  an error writes it to the real file and the *next* test's health.init()
  loads it back, producing failures that depend on execution order.
  """
  _health_mod._LOG_DIR = tmp_path
  _health_mod._LOG_PATH = tmp_path / 'health.jsonl'


@pytest.fixture(autouse=True)
def _isolate_quiet_wake(tmp_path: Path) -> Generator[None, None, None]:
  """Point the pending-wake file at a temp directory and disarm timers.

  Same reasoning as the health log: a pending wake persists to
  data/quiet.json, and a live Timer from one test must not fire into the next.
  """
  _quiet_mod._DATA_DIR = tmp_path
  _quiet_mod._WAKE_PATH = tmp_path / 'quiet.json'
  yield
  _quiet_mod.cancel_pending_wake()


@pytest.fixture(autouse=True)
def _reset_health_state() -> Generator[None, None, None]:
  """Reset health state and stop any periodic log timers after each test."""
  yield
  _health_mod.reset()


@pytest.fixture
def require_env(request: pytest.FixtureRequest) -> None:
  """Skip the test if any env vars listed in @pytest.mark.require_env are unset."""
  marker = request.node.get_closest_marker('require_env')
  if marker is None:
    return
  for var in marker.args:
    if not os.environ.get(var, '').strip():
      pytest.skip(f'{var!r} not set')
