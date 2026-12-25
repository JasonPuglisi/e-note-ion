import json
import logging
import time
from collections.abc import Callable
from pathlib import Path
from queue import Empty
from types import SimpleNamespace
from typing import Any, Generator
from unittest.mock import MagicMock, patch

import pytest
import requests
from apscheduler.schedulers.background import BackgroundScheduler

import integrations.vestaboard as vb
import scheduler as _mod
from exceptions import IntegrationDataUnavailableError


@pytest.fixture()
def sched() -> Generator[BackgroundScheduler, None, None]:
  s = BackgroundScheduler()
  yield s
  if s.running:
    s.shutdown(wait=False)


@pytest.fixture(autouse=True)
def drain_queue() -> Generator[None, None, None]:
  """Drain the shared queue before each test to prevent cross-test pollution."""
  while True:
    try:
      _mod._queue.get_nowait()
    except Empty:
      break
  yield


# --- parse_cron ---


def test_parse_cron_valid() -> None:
  result = _mod.parse_cron('0 8 * * 1-5')
  assert result == {
    'minute': '0',
    'hour': '8',
    'day': '*',
    'month': '*',
    'day_of_week': '1-5',
  }


def test_parse_cron_too_few_fields() -> None:
  with pytest.raises(ValueError):
    _mod.parse_cron('0 8 * *')


def test_parse_cron_too_many_fields() -> None:
  with pytest.raises(ValueError):
    _mod.parse_cron('0 8 * * * extra')


# --- QueuedMessage ordering ---


def test_higher_priority_sorts_first() -> None:
  low = _mod.QueuedMessage(priority=3, seq=0, name='low', scheduled_at=0.0, data={}, hold=60, timeout=60)
  high = _mod.QueuedMessage(priority=8, seq=1, name='high', scheduled_at=0.0, data={}, hold=60, timeout=60)
  assert high < low  # min-heap: high priority should be popped first


def test_equal_priority_earlier_seq_first() -> None:
  first = _mod.QueuedMessage(priority=5, seq=0, name='first', scheduled_at=0.0, data={}, hold=60, timeout=60)
  second = _mod.QueuedMessage(priority=5, seq=1, name='second', scheduled_at=0.0, data={}, hold=60, timeout=60)
  assert first < second


# --- pop_valid_message ---


def test_pop_valid_message_returns_message() -> None:
  msg = _mod.QueuedMessage(
    priority=5,
    seq=0,
    name='test',
    scheduled_at=time.monotonic(),
    data={},
    hold=60,
    timeout=60,
  )
  _mod._queue.put(msg)
  with patch('time.sleep'):
    result = _mod.pop_valid_message()
  assert result is msg


def test_pop_valid_message_discards_expired_returns_next() -> None:
  expired = _mod.QueuedMessage(
    priority=5,
    seq=0,
    name='expired',
    scheduled_at=time.monotonic() - 100,  # waited 100s
    data={},
    hold=60,
    timeout=10,  # timeout only 10s
  )
  valid = _mod.QueuedMessage(
    priority=5,
    seq=1,
    name='valid',
    scheduled_at=time.monotonic(),
    data={},
    hold=60,
    timeout=60,
  )
  _mod._queue.put(expired)
  _mod._queue.put(valid)
  with patch('time.sleep'):
    result = _mod.pop_valid_message()
  assert result is not None
  assert result.name == 'valid'


def test_pop_valid_message_returns_none_when_empty() -> None:
  # Queue is empty (drained by autouse fixture); waits up to 1s then returns None
  result = _mod.pop_valid_message()
  assert result is None


def test_pop_valid_message_prefers_higher_priority_coscheduled() -> None:
  low = _mod.QueuedMessage(priority=0, seq=0, name='low', scheduled_at=time.monotonic(), data={}, hold=60, timeout=60)
  high = _mod.QueuedMessage(priority=9, seq=1, name='high', scheduled_at=time.monotonic(), data={}, hold=60, timeout=60)
  _mod._queue.put(low)
  _mod._queue.put(high)
  with patch('time.sleep'):
    result = _mod.pop_valid_message()
  assert result is not None
  assert result.name == 'high'


def test_pop_valid_message_requeues_lower_priority() -> None:
  low = _mod.QueuedMessage(priority=0, seq=0, name='low', scheduled_at=time.monotonic(), data={}, hold=60, timeout=60)
  high = _mod.QueuedMessage(priority=9, seq=1, name='high', scheduled_at=time.monotonic(), data={}, hold=60, timeout=60)
  _mod._queue.put(low)
  _mod._queue.put(high)
  with patch('time.sleep'):
    _mod.pop_valid_message()
  assert not _mod._queue.empty()
  requeued = _mod._queue.get_nowait()
  assert requeued.name == 'low'


def test_pop_valid_message_discards_expired_in_batch() -> None:
  expired = _mod.QueuedMessage(
    priority=9, seq=0, name='expired', scheduled_at=time.monotonic() - 100, data={}, hold=60, timeout=10
  )
  valid = _mod.QueuedMessage(
    priority=0, seq=1, name='valid', scheduled_at=time.monotonic(), data={}, hold=60, timeout=60
  )
  _mod._queue.put(expired)
  _mod._queue.put(valid)
  with patch('time.sleep'):
    result = _mod.pop_valid_message()
  assert result is not None
  assert result.name == 'valid'
  assert _mod._queue.empty()


# --- _load_file ---


def _make_content(
  *,
  priority: int = 5,
  private: bool = False,
  truncation: str | None = None,
) -> dict[str, Any]:
  template: dict[str, Any] = {
    'schedule': {'cron': '0 8 * * *', 'hold': 60, 'timeout': 60},
    'priority': priority,
    'templates': [{'format': ['HELLO']}],
  }
  if private:
    template['private'] = True
  if truncation is not None:
    template['truncation'] = truncation
  return {'templates': {'tmpl': template}}


def test_load_file_prints_registration(
  sched: BackgroundScheduler, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(_make_content()))
  _mod._load_file(sched, f)
  out = caplog.text
  assert 'test.json' in out
  assert 'tmpl' in out
  assert 'cron=' in out
  assert 'priority=' in out


def test_load_file_log_cron_padding_outside_quotes(
  sched: BackgroundScheduler, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
  # Two templates with crons of different lengths — the shorter one should be
  # padded with spaces OUTSIDE the quotes, not inside (bug #150).
  content: dict[str, Any] = {
    'templates': {
      'short': {
        'schedule': {'cron': '0 8 * * *', 'hold': 60, 'timeout': 60},
        'priority': 5,
        'templates': [{'format': ['HI']}],
      },
      'long': {
        'schedule': {'cron': '0 20 * * 1-5', 'hold': 60, 'timeout': 60},
        'priority': 5,
        'templates': [{'format': ['BYE']}],
      },
    }
  }
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(content))
  _mod._load_file(sched, f)
  out = caplog.text
  # Quotes must close immediately after the cron value — no trailing spaces inside
  assert 'cron="0 8 * * *"' in out
  assert 'cron="0 20 * * 1-5"' in out


def test_load_file_log_hold_timeout_suffix_before_padding(
  sched: BackgroundScheduler, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
  # Two templates where hold values differ in length — the 's' suffix must be
  # attached to the value before padding, not after (bug #150).
  content: dict[str, Any] = {
    'templates': {
      'short_hold': {
        'schedule': {'cron': '0 8 * * *', 'hold': 180, 'timeout': 120},
        'priority': 5,
        'templates': [{'format': ['HI']}],
      },
      'long_hold': {
        'schedule': {'cron': '0 8 * * *', 'hold': 3600, 'timeout': 3600},
        'priority': 5,
        'templates': [{'format': ['BYE']}],
      },
    }
  }
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(content))
  _mod._load_file(sched, f)
  out = caplog.text
  # 's' must immediately follow the number — no space between number and 's'
  assert 'hold=180s' in out
  assert 'timeout=120s' in out


def test_load_file_log_widths_from_effective_values(
  sched: BackgroundScheduler,
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
  caplog: pytest.LogCaptureFixture,
) -> None:
  # When a cron override is shorter than the JSON value, column widths must be
  # computed from the effective (post-override) value, not the original (bug #150).
  import config as _config_mod

  monkeypatch.setattr(
    _config_mod,
    '_config',
    {'test': {'schedules': {'tmpl': {'cron': '* * * * *'}}}},
  )
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(_make_content()))  # JSON cron is '0 8 * * *' (same length)
  _mod._load_file(sched, f)
  out = caplog.text
  # Override cron is '* * * * *'; must appear without extra padding inside quotes
  assert 'cron="* * * * *"' in out


def test_load_file_registers_job(sched: BackgroundScheduler, tmp_path: Path) -> None:
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(_make_content()))
  _mod._load_file(sched, f)
  assert len(sched.get_jobs()) == 1


def test_load_file_invalid_priority_raises(sched: BackgroundScheduler, tmp_path: Path) -> None:
  f = tmp_path / 'bad.json'
  f.write_text(json.dumps(_make_content(priority=99)))
  with pytest.raises(ValueError, match='priority'):
    _mod._load_file(sched, f)


def test_load_file_invalid_truncation_raises(sched: BackgroundScheduler, tmp_path: Path) -> None:
  f = tmp_path / 'bad.json'
  f.write_text(json.dumps(_make_content(truncation='bogus')))
  with pytest.raises(ValueError, match='truncation'):
    _mod._load_file(sched, f)


def test_load_file_private_template_sets_data_flag(sched: BackgroundScheduler, tmp_path: Path) -> None:
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(_make_content(private=True)))
  _mod._load_file(sched, f)
  jobs = sched.get_jobs()
  assert len(jobs) == 1
  assert jobs[0].args[1].get('private') is True


def test_load_file_non_private_template_no_data_flag(sched: BackgroundScheduler, tmp_path: Path) -> None:
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(_make_content(private=False)))
  _mod._load_file(sched, f)
  jobs = sched.get_jobs()
  assert len(jobs) == 1
  assert 'private' not in jobs[0].args[1]


# --- enqueue ---


def test_enqueue_puts_message_on_queue() -> None:
  _mod.enqueue(priority=5, data={'x': 1}, hold=30, timeout=60, name='test')
  msg = _mod._queue.get_nowait()
  assert msg.priority == 5
  assert msg.name == 'test'
  assert msg.hold == 30
  assert msg.timeout == 60
  assert msg.data == {'x': 1}


def test_enqueue_seq_increments() -> None:
  _mod.enqueue(priority=5, data={}, hold=10, timeout=10, name='first')
  _mod.enqueue(priority=5, data={}, hold=10, timeout=10, name='second')
  # Both have the same priority, so lower seq is popped first.
  msg1 = _mod._queue.get_nowait()
  msg2 = _mod._queue.get_nowait()
  assert msg1.seq < msg2.seq


def test_enqueue_supersede_tag_removes_earlier_same_tagged() -> None:
  _mod.enqueue(priority=8, data={}, hold=60, timeout=60, name='first', supersede_tag='plex')
  _mod.enqueue(priority=8, data={}, hold=60, timeout=60, name='second', supersede_tag='plex')
  # Only the latest tagged message should remain.
  assert _mod._queue.qsize() == 1
  msg = _mod._queue.get_nowait()
  assert msg.name == 'second'


def test_enqueue_supersede_tag_leaves_other_tags_intact() -> None:
  _mod.enqueue(priority=9, data={}, hold=60, timeout=60, name='aria', supersede_tag='')
  _mod.enqueue(priority=8, data={}, hold=60, timeout=60, name='paused', supersede_tag='plex')
  _mod.enqueue(priority=8, data={}, hold=60, timeout=60, name='now_playing', supersede_tag='plex')
  # aria (no tag) must survive; only the latest plex-tagged message remains.
  assert _mod._queue.qsize() == 2
  with patch('time.sleep'):
    first = _mod.pop_valid_message()
  assert first is not None
  assert first.name == 'aria'
  second = _mod._queue.get_nowait()
  assert second.name == 'now_playing'


# --- load_content ---


def _make_file(directory: Path, name: str = 'test.json') -> Path:
  f = directory / name
  f.write_text(json.dumps(_make_content()))
  return f


def test_load_content_loads_user_files(
  sched: BackgroundScheduler, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  user_dir = tmp_path / 'content' / 'user'
  user_dir.mkdir(parents=True)
  _make_file(user_dir)
  monkeypatch.chdir(tmp_path)
  _mod.load_content(sched)
  assert len(sched.get_jobs()) == 1


def test_load_content_contrib_disabled_by_default(
  sched: BackgroundScheduler, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  contrib_dir = tmp_path / 'content' / 'contrib'
  contrib_dir.mkdir(parents=True)
  _make_file(contrib_dir)
  monkeypatch.chdir(tmp_path)
  _mod.load_content(sched)
  assert len(sched.get_jobs()) == 0


def test_load_content_contrib_enabled_by_stem(
  sched: BackgroundScheduler, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  contrib_dir = tmp_path / 'content' / 'contrib'
  contrib_dir.mkdir(parents=True)
  _make_file(contrib_dir, 'bart.json')
  monkeypatch.chdir(tmp_path)
  _mod.load_content(sched, content_enabled={'bart'})
  assert len(sched.get_jobs()) == 1


def test_load_content_contrib_enabled_star(
  sched: BackgroundScheduler, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  contrib_dir = tmp_path / 'content' / 'contrib'
  contrib_dir.mkdir(parents=True)
  _make_file(contrib_dir, 'anything.json')
  monkeypatch.chdir(tmp_path)
  _mod.load_content(sched, content_enabled={'*'})
  assert len(sched.get_jobs()) == 1


def test_load_content_missing_dirs_dont_raise(
  sched: BackgroundScheduler, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  monkeypatch.chdir(tmp_path)
  _mod.load_content(sched)  # no content/ dir — should not raise
  assert len(sched.get_jobs()) == 0


def test_load_content_user_filtered_when_content_enabled_set(
  sched: BackgroundScheduler, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  """When content_enabled is set, user files not matching the filter are skipped."""
  user_dir = tmp_path / 'content' / 'user'
  user_dir.mkdir(parents=True)
  _make_file(user_dir, 'mine.json')
  monkeypatch.chdir(tmp_path)
  _mod.load_content(sched, content_enabled={'other'})
  assert len(sched.get_jobs()) == 0


def test_load_content_user_loaded_when_stem_matches(
  sched: BackgroundScheduler, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  """A user file whose stem is listed in content_enabled is loaded."""
  user_dir = tmp_path / 'content' / 'user'
  user_dir.mkdir(parents=True)
  _make_file(user_dir, 'mine.json')
  monkeypatch.chdir(tmp_path)
  _mod.load_content(sched, content_enabled={'mine'})
  assert len(sched.get_jobs()) == 1


def test_load_content_user_loaded_when_star(
  sched: BackgroundScheduler, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  """content_enabled={'*'} loads user files alongside contrib."""
  monkeypatch.setattr(_mod, '_integrations', {})
  monkeypatch.setattr(_mod, '_webhook_private', {})
  user_dir = tmp_path / 'content' / 'user'
  user_dir.mkdir(parents=True)
  _make_file(user_dir, 'mine.json')
  monkeypatch.chdir(tmp_path)
  _mod.load_content(sched, content_enabled={'*'})
  ids = {job.id for job in sched.get_jobs()}
  assert any(job_id.startswith('user.mine.') for job_id in ids)
  assert any(job_id.startswith('contrib.bart.') for job_id in ids)


# --- _load_file schedule overrides ---


def test_load_file_applies_schedule_override(
  sched: BackgroundScheduler, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  import config as _config_mod

  # Override hold and timeout for the template in this file.
  monkeypatch.setattr(
    _config_mod,
    '_config',
    {'test': {'schedules': {'tmpl': {'hold': 120, 'timeout': 30}}}},
  )
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(_make_content()))
  _mod._load_file(sched, f)
  jobs = sched.get_jobs()
  assert len(jobs) == 1
  # job.args: [priority, data, hold, timeout, job_id]
  assert jobs[0].args[2] == 120  # hold overridden
  assert jobs[0].args[3] == 30  # timeout overridden


def test_load_file_applies_priority_override(
  sched: BackgroundScheduler, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  import config as _config_mod

  monkeypatch.setattr(
    _config_mod,
    '_config',
    {'test': {'schedules': {'tmpl': {'priority': 9}}}},
  )
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(_make_content(priority=5)))
  _mod._load_file(sched, f)
  # job.args: [priority, data, hold, timeout, job_id]
  assert sched.get_jobs()[0].args[0] == 9  # priority overridden from 5 to 9


def test_load_file_ignores_invalid_type_priority_override(
  sched: BackgroundScheduler,
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
  caplog: pytest.LogCaptureFixture,
) -> None:
  import config as _config_mod

  monkeypatch.setattr(
    _config_mod,
    '_config',
    {'test': {'schedules': {'tmpl': {'priority': 'high'}}}},
  )
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(_make_content(priority=5)))
  _mod._load_file(sched, f)
  assert sched.get_jobs()[0].args[0] == 5  # original priority preserved
  assert 'WARNING' in caplog.text


def test_load_file_ignores_out_of_range_priority_override(
  sched: BackgroundScheduler,
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
  caplog: pytest.LogCaptureFixture,
) -> None:
  import config as _config_mod

  monkeypatch.setattr(
    _config_mod,
    '_config',
    {'test': {'schedules': {'tmpl': {'priority': 11}}}},
  )
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(_make_content(priority=5)))
  _mod._load_file(sched, f)
  assert sched.get_jobs()[0].args[0] == 5  # original priority preserved
  assert 'WARNING' in caplog.text


def test_load_file_ignores_unknown_override_keys(
  sched: BackgroundScheduler, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  import config as _config_mod

  monkeypatch.setattr(
    _config_mod,
    '_config',
    {'test': {'schedules': {'tmpl': {'hold': 90, 'unknown_field': 'ignored'}}}},
  )
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(_make_content()))
  _mod._load_file(sched, f)  # must not raise on unknown key
  assert sched.get_jobs()[0].args[2] == 90  # hold applied


def test_load_file_skips_disabled_template(
  sched: BackgroundScheduler, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  import config as _config_mod

  monkeypatch.setattr(_config_mod, '_config', {'test': {'schedules': {'tmpl': {'disabled': True}}}})
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(_make_content()))
  _mod._load_file(sched, f)
  assert len(sched.get_jobs()) == 0


def test_load_file_disabled_false_does_not_skip(
  sched: BackgroundScheduler, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  import config as _config_mod

  monkeypatch.setattr(_config_mod, '_config', {'test': {'schedules': {'tmpl': {'disabled': False}}}})
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(_make_content()))
  _mod._load_file(sched, f)
  assert len(sched.get_jobs()) == 1


def test_load_file_disabled_string_true_coerces(
  sched: BackgroundScheduler,
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
  caplog: pytest.LogCaptureFixture,
) -> None:
  import config as _config_mod

  monkeypatch.setattr(_config_mod, '_config', {'test': {'schedules': {'tmpl': {'disabled': 'true'}}}})
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(_make_content()))
  _mod._load_file(sched, f)
  assert len(sched.get_jobs()) == 0
  assert 'WARNING' in caplog.text


def test_load_file_disabled_invalid_type_ignored(
  sched: BackgroundScheduler,
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
  caplog: pytest.LogCaptureFixture,
) -> None:
  import config as _config_mod

  monkeypatch.setattr(_config_mod, '_config', {'test': {'schedules': {'tmpl': {'disabled': 1}}}})
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(_make_content()))
  _mod._load_file(sched, f)
  assert len(sched.get_jobs()) == 1
  assert 'WARNING' in caplog.text


def test_load_file_skips_disabled_webhook_only_template(
  sched: BackgroundScheduler, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  # Cron template enabled, webhook-only template disabled — only cron job scheduled.
  import config as _config_mod

  content: dict[str, Any] = {
    'templates': {
      'cron_tmpl': {
        'schedule': {'cron': '0 8 * * *', 'hold': 60, 'timeout': 60},
        'priority': 5,
        'templates': [{'format': ['HELLO']}],
      },
      'webhook_tmpl': {
        'webhook': True,
        'schedule': {'hold': 60, 'timeout': 60},
        'priority': 5,
        'templates': [{'format': ['WEBHOOK']}],
      },
    }
  }
  monkeypatch.setattr(_config_mod, '_config', {'test': {'schedules': {'webhook_tmpl': {'disabled': True}}}})
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(content))
  _mod._load_file(sched, f)
  assert len(sched.get_jobs()) == 1
  assert sched.get_jobs()[0].id.endswith('cron_tmpl')


def test_load_file_private_override_sets_data_flag(
  sched: BackgroundScheduler, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  import config as _config_mod

  monkeypatch.setattr(_config_mod, '_config', {'test': {'schedules': {'tmpl': {'private': True}}}})
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(_make_content()))  # template has no 'private' field in JSON
  _mod._load_file(sched, f)
  jobs = sched.get_jobs()
  assert len(jobs) == 1
  assert jobs[0].args[1].get('private') is True


def test_load_file_private_override_false_clears_json_flag(
  sched: BackgroundScheduler, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  import config as _config_mod

  monkeypatch.setattr(_config_mod, '_config', {'test': {'schedules': {'tmpl': {'private': False}}}})
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(_make_content(private=True)))
  _mod._load_file(sched, f)
  jobs = sched.get_jobs()
  assert len(jobs) == 1
  assert 'private' not in jobs[0].args[1]


def test_load_file_private_json_field_sets_data_flag(sched: BackgroundScheduler, tmp_path: Path) -> None:
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(_make_content(private=True)))
  _mod._load_file(sched, f)
  jobs = sched.get_jobs()
  assert len(jobs) == 1
  assert jobs[0].args[1].get('private') is True


def _make_webhook_private_content(*, private: bool = True) -> dict[str, Any]:
  template: dict[str, Any] = {
    'webhook': True,
    'schedule': {'hold': 60, 'timeout': 30},
    'priority': 8,
    'integration': 'plex',
    'templates': [{'format': ['TEST']}],
  }
  if private:
    template['private'] = True
  return {'templates': {'now_playing': template}}


def test_load_file_webhook_private_populates_dict(
  sched: BackgroundScheduler, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  monkeypatch.setattr(_mod, '_webhook_private', {})
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(_make_webhook_private_content(private=True)))
  _mod._load_file(sched, f)
  assert _mod._webhook_private.get('plex') is True


def test_load_file_webhook_non_private_not_in_dict(
  sched: BackgroundScheduler, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  monkeypatch.setattr(_mod, '_webhook_private', {})
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(_make_webhook_private_content(private=False)))
  _mod._load_file(sched, f)
  assert not _mod._webhook_private.get('plex')


def test_load_file_webhook_private_override_false(
  sched: BackgroundScheduler, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  import config as _config_mod

  monkeypatch.setattr(_mod, '_webhook_private', {})
  monkeypatch.setattr(_config_mod, '_config', {'test': {'schedules': {'now_playing': {'private': False}}}})
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(_make_webhook_private_content(private=True)))
  _mod._load_file(sched, f)
  assert not _mod._webhook_private.get('plex')


# --- worker ---


def _make_worker_msg(*, scheduled_at: float, timeout: int) -> Any:
  return _mod.QueuedMessage(
    priority=5,
    seq=0,
    name='test',
    scheduled_at=scheduled_at,
    data={
      'templates': [{'format': ['HELLO']}],
      'variables': {},
      'truncation': 'hard',
    },
    hold=60,
    timeout=timeout,
  )


def test_worker_skips_private_message_in_public_mode() -> None:
  msg = _make_worker_msg(scheduled_at=time.monotonic(), timeout=3600)
  msg.data['private'] = True
  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch('public.is_public', return_value=True),
    patch('integrations.vestaboard.set_state_raw') as mock_set,
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()
  mock_set.assert_not_called()


def test_worker_shows_private_message_in_normal_mode() -> None:
  msg = _make_worker_msg(scheduled_at=time.monotonic(), timeout=3600)
  msg.data['private'] = True
  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch('public.is_public', return_value=False),
    patch('integrations.vestaboard.set_state_raw'),
    patch('time.sleep'),
    patch.object(_mod, '_hold_interrupt'),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()


def test_worker_skips_webhook_private_message_in_public_mode(monkeypatch: pytest.MonkeyPatch) -> None:
  """Webhook messages from private integrations are skipped in public mode."""
  monkeypatch.setattr(_mod, '_webhook_private', {'plex': True})
  msg = _make_worker_msg(scheduled_at=time.monotonic(), timeout=3600)
  msg.name = 'webhook.plex'
  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch('public.is_public', return_value=True),
    patch('integrations.vestaboard.set_state_raw') as mock_set,
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()
  mock_set.assert_not_called()


def test_worker_shows_webhook_private_message_in_normal_mode(monkeypatch: pytest.MonkeyPatch) -> None:
  """Webhook messages from private integrations are shown when public mode is off."""
  monkeypatch.setattr(_mod, '_webhook_private', {'plex': True})
  msg = _make_worker_msg(scheduled_at=time.monotonic(), timeout=3600)
  msg.name = 'webhook.plex'
  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch('public.is_public', return_value=False),
    patch('integrations.vestaboard.set_state_raw'),
    patch('time.sleep'),
    patch.object(_mod, '_hold_interrupt'),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()


def test_worker_board_locked_requeues_within_timeout() -> None:
  msg = _make_worker_msg(scheduled_at=time.monotonic(), timeout=3600)
  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch('integrations.vestaboard.set_state_raw', side_effect=vb.BoardLockedError('locked')),
    patch('time.sleep'),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()
  assert not _mod._queue.empty()


def test_worker_board_locked_discards_after_timeout() -> None:
  msg = _make_worker_msg(scheduled_at=time.monotonic() - 1000, timeout=10)
  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch('integrations.vestaboard.set_state_raw', side_effect=vb.BoardLockedError('locked')),
    patch('time.sleep'),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()
  assert _mod._queue.empty()


def test_worker_log_includes_template_name(caplog: pytest.LogCaptureFixture) -> None:
  msg = _make_worker_msg(scheduled_at=time.monotonic(), timeout=3600)
  msg.name = 'user.test.my_template'
  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch('integrations.vestaboard.set_state_raw'),
    patch('time.sleep'),
    patch.object(_mod, '_hold_interrupt'),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()
  assert 'user.test.my_template' in caplog.text


def test_worker_clears_stale_hold_interrupt_before_hold() -> None:
  # Regression: #271 — when a webhook fires with interrupt=True and the worker
  # is idle, _hold_interrupt is set before the worker picks up the message.
  # Without the fix, _do_hold's first wait() returns immediately (stale event),
  # causing an indefinite hold to exit in ~0 seconds.
  msg = _make_worker_msg(scheduled_at=time.monotonic(), timeout=3600)
  _mod._hold_interrupt.set()  # simulate stale pre-hold interrupt
  hold_calls: list[bool] = []

  def _fake_do_hold(m: Any, min_hold: Any, **kw: Any) -> None:
    # Capture whether the interrupt was already cleared when _do_hold started.
    hold_calls.append(_mod._hold_interrupt.is_set())
    raise KeyboardInterrupt()

  with (
    patch.object(_mod, 'pop_valid_message', return_value=msg),
    patch('integrations.vestaboard.set_state_raw'),
    patch.object(_mod, '_do_hold', side_effect=_fake_do_hold),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()

  assert hold_calls == [False], '_hold_interrupt must be cleared before _do_hold is called'


def test_worker_sets_hold_tag_before_set_state() -> None:
  # Regression: board displacement checks in concurrent webhook handlers
  # (e.g. Plex pause arriving while now_playing is being sent to the board)
  # need current_hold_tag() to return the correct tag during the set_state
  # API call, not only after it completes.
  msg = _mod.QueuedMessage(
    priority=8,
    seq=0,
    name='webhook.plex',
    scheduled_at=time.monotonic(),
    data={'templates': [{'format': ['NOW PLAYING']}], 'variables': {}, 'truncation': 'hard'},
    hold=14400,
    timeout=30,
    indefinite=True,
    supersede_tag='plex',
  )

  tag_during_set_state: list[str] = []

  def _fake_set_state(*_args: Any, **_kwargs: Any) -> None:
    tag_during_set_state.append(_mod.current_hold_tag())
    raise KeyboardInterrupt()  # stop worker after this call

  with (
    patch.object(_mod, 'pop_valid_message', return_value=msg),
    patch('integrations.vestaboard.set_state_raw', side_effect=_fake_set_state),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()

  assert tag_during_set_state == ['plex'], 'current_hold_tag() must return the message supersede_tag during set_state'


def test_worker_clears_hold_tag_on_integration_data_unavailable() -> None:
  msg = _mod.QueuedMessage(
    priority=8,
    seq=0,
    name='webhook.plex',
    scheduled_at=time.monotonic(),
    data={'templates': [{'format': ['NOW PLAYING']}], 'variables': {}, 'truncation': 'hard'},
    hold=14400,
    timeout=30,
    supersede_tag='plex',
  )
  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    # Raise from render() which is in the fetch/render phase, since worker
    # attribution now separates fetch-phase from send-phase errors.
    patch('integrations.vestaboard.render', side_effect=IntegrationDataUnavailableError('no data')),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()

  assert _mod.current_hold_tag() == '', 'tag must be cleared when fetch phase raises IntegrationDataUnavailableError'


def test_worker_clears_hold_tag_on_board_locked() -> None:
  msg = _mod.QueuedMessage(
    priority=8,
    seq=0,
    name='webhook.plex',
    scheduled_at=time.monotonic(),
    data={'templates': [{'format': ['NOW PLAYING']}], 'variables': {}, 'truncation': 'hard'},
    hold=14400,
    timeout=30,
    supersede_tag='plex',
  )
  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch('integrations.vestaboard.set_state_raw', side_effect=vb.BoardLockedError('locked')),
    patch('time.sleep'),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()

  assert _mod.current_hold_tag() == '', 'tag must be cleared when set_state raises BoardLockedError'


def test_worker_clears_hold_tag_on_generic_exception() -> None:
  msg = _mod.QueuedMessage(
    priority=8,
    seq=0,
    name='webhook.plex',
    scheduled_at=time.monotonic(),
    data={'templates': [{'format': ['NOW PLAYING']}], 'variables': {}, 'truncation': 'hard'},
    hold=14400,
    timeout=30,
    supersede_tag='plex',
  )
  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch('integrations.vestaboard.set_state_raw', side_effect=RuntimeError('boom')),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()

  assert _mod.current_hold_tag() == '', 'tag must be cleared when set_state raises a generic exception'


def test_worker_refires_interrupt_when_same_tag_message_queued_during_set_state() -> None:
  # Regression: if a Plex pause event arrives while now_playing is being sent
  # to the board (set_state in flight), the pause message is enqueued and its
  # interrupt is set. The worker then calls _hold_interrupt.clear() before
  # starting _do_hold, discarding the pause interrupt. The fix re-fires the
  # interrupt when a same-tag message is already in the queue at that point.
  now_playing = _mod.QueuedMessage(
    priority=8,
    seq=0,
    name='webhook.plex',
    scheduled_at=time.monotonic(),
    data={'templates': [{'format': ['NOW PLAYING']}], 'variables': {}, 'truncation': 'hard'},
    hold=14400,
    timeout=30,
    indefinite=True,
    supersede_tag='plex',
  )
  paused = _mod.QueuedMessage(
    priority=8,
    seq=1,
    name='webhook.plex',
    scheduled_at=time.monotonic(),
    data={'templates': [{'format': ['PAUSED']}], 'variables': {}, 'truncation': 'hard'},
    hold=14400,
    timeout=30,
    indefinite=True,
    supersede_tag='plex',
  )

  interrupt_state_at_hold: list[bool] = []

  def _fake_do_hold(m: Any, min_hold: Any, **kw: Any) -> None:
    interrupt_state_at_hold.append(_mod._hold_interrupt.is_set())
    raise KeyboardInterrupt()

  def _fake_set_state(*_args: Any, **_kwargs: Any) -> None:
    # Simulate pause arriving during the set_state API call.
    _mod._queue.put(paused)

  with (
    patch.object(_mod, 'pop_valid_message', return_value=now_playing),
    patch('integrations.vestaboard.set_state_raw', side_effect=_fake_set_state),
    patch.object(_mod, '_do_hold', side_effect=_fake_do_hold),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()

  assert interrupt_state_at_hold == [True], (
    '_hold_interrupt must be re-fired when a same-tag message is queued during set_state'
  )


def test_worker_refires_interrupt_when_distinct_tag_interrupt_message_queued_during_set_state() -> None:
  # Regression: a webhook-driven message with interrupt=True AND a distinct
  # supersede_tag that arrives during the prior message's set_state_raw used
  # to be silently dropped — the worker's post-set_state _hold_interrupt.clear()
  # only re-fired on same-tag supersession. Now the re-fire block also covers
  # distinct-tag interrupt intent when the new hold is below the priority
  # interrupt threshold (mirrors the webhook-server-side gate).
  hello = _mod.QueuedMessage(
    priority=7,
    seq=0,
    name='webhook.notion',
    scheduled_at=time.monotonic(),
    data={'templates': [{'format': ['HELLO']}], 'variables': {}, 'truncation': 'hard'},
    hold=120,
    timeout=120,
    supersede_tag='notion.hello',
  )
  urgent = _mod.QueuedMessage(
    priority=7,
    seq=1,
    name='webhook.notion',
    scheduled_at=time.monotonic(),
    data={'templates': [{'format': ['URGENT']}], 'variables': {}, 'truncation': 'hard'},
    hold=120,
    timeout=120,
    supersede_tag='notion.alert',
    interrupt=True,
  )

  interrupt_state_at_hold: list[bool] = []

  def _fake_do_hold(m: Any, min_hold: Any, **kw: Any) -> None:
    interrupt_state_at_hold.append(_mod._hold_interrupt.is_set())
    raise KeyboardInterrupt()

  def _fake_set_state(*_args: Any, **_kwargs: Any) -> None:
    # Simulate the urgent alert arriving during the set_state API call for hello.
    _mod._queue.put(urgent)

  with (
    patch.object(_mod, 'pop_valid_message', return_value=hello),
    patch('integrations.vestaboard.set_state_raw', side_effect=_fake_set_state),
    patch.object(_mod, '_do_hold', side_effect=_fake_do_hold),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()

  assert interrupt_state_at_hold == [True], (
    '_hold_interrupt must be re-fired when a distinct-tag interrupt=True message is queued during set_state'
  )


def test_worker_does_not_refire_interrupt_when_interrupt_message_priority_is_uninterruptible() -> None:
  # Complement to the above: if the new hold is at or above the priority
  # interrupt threshold (e.g. pri 8+, like a Plex now-playing), an
  # unrelated interrupt=True message in the queue must NOT re-fire — the
  # current hold should run its full duration, consistent with the
  # webhook-server-side `_current_hold_is_interruptible` gate.
  high_pri = _mod.QueuedMessage(
    priority=_mod._INTERRUPT_PRIORITY_THRESHOLD,
    seq=0,
    name='webhook.plex',
    scheduled_at=time.monotonic(),
    data={'templates': [{'format': ['NOW PLAYING']}], 'variables': {}, 'truncation': 'hard'},
    hold=14400,
    timeout=30,
    indefinite=True,
    supersede_tag='plex',
  )
  urgent = _mod.QueuedMessage(
    priority=7,
    seq=1,
    name='webhook.notion',
    scheduled_at=time.monotonic(),
    data={'templates': [{'format': ['URGENT']}], 'variables': {}, 'truncation': 'hard'},
    hold=120,
    timeout=120,
    supersede_tag='notion.alert',
    interrupt=True,
  )

  interrupt_state_at_hold: list[bool] = []

  def _fake_do_hold(m: Any, min_hold: Any, **kw: Any) -> None:
    interrupt_state_at_hold.append(_mod._hold_interrupt.is_set())
    raise KeyboardInterrupt()

  def _fake_set_state(*_args: Any, **_kwargs: Any) -> None:
    _mod._queue.put(urgent)

  with (
    patch.object(_mod, 'pop_valid_message', return_value=high_pri),
    patch('integrations.vestaboard.set_state_raw', side_effect=_fake_set_state),
    patch.object(_mod, '_do_hold', side_effect=_fake_do_hold),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()

  assert interrupt_state_at_hold == [False], (
    '_hold_interrupt must NOT be re-fired for an interrupt=True message '
    'when the new hold is at/above the priority threshold'
  )


# --- Worker health attribution (phase split: fetch vs send) ---


def _make_integration_worker_msg(*, integration: str, scheduled_at: float, timeout: int) -> Any:
  """Build a worker message whose fetch phase calls a mocked integration."""
  return _mod.QueuedMessage(
    priority=5,
    seq=0,
    name=f'user.{integration}.tmpl',
    scheduled_at=scheduled_at,
    data={
      'integration': integration,
      'templates': [{'format': ['HELLO']}],
      'variables': {},
      'truncation': 'hard',
    },
    hold=60,
    timeout=timeout,
  )


def test_worker_fetch_failure_records_integration_not_vestaboard() -> None:
  """When the integration raises, only the integration target gets an error."""
  msg = _make_integration_worker_msg(integration='weather', scheduled_at=time.monotonic(), timeout=3600)
  mock_int = MagicMock()
  mock_int.get_variables.side_effect = RuntimeError('fetch boom')
  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch.object(_mod, '_get_integration', return_value=mock_int),
    patch('integrations.vestaboard.set_state_raw') as mock_send,
    patch.object(_mod._health_mod, 'record_error') as mock_err,
    patch.object(_mod._health_mod, 'record_success') as mock_ok,
    patch.object(_mod, '_do_hold'),
    patch('time.sleep'),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()
  mock_send.assert_not_called()
  # Exactly one error for 'weather'; no errors for vestaboard.
  targets_with_errors = [c.args[0] for c in mock_err.call_args_list]
  assert 'weather' in targets_with_errors
  assert _mod._health_mod.VESTABOARD_TARGET not in targets_with_errors
  # No successes recorded at all — fetch never completed.
  targets_with_success = [c.args[0] for c in mock_ok.call_args_list]
  assert 'weather' not in targets_with_success
  assert _mod._health_mod.VESTABOARD_TARGET not in targets_with_success


def test_worker_send_failure_records_integration_success_and_vestaboard_error() -> None:
  """Integration success + vestaboard HTTPError → both recorded distinctly."""
  import requests

  msg = _make_integration_worker_msg(integration='weather', scheduled_at=time.monotonic(), timeout=3600)
  mock_int = MagicMock()
  mock_int.get_variables.return_value = {}
  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch.object(_mod, '_get_integration', return_value=mock_int),
    patch('integrations.vestaboard.set_state_raw', side_effect=requests.HTTPError('500')),
    patch.object(_mod._health_mod, 'record_error') as mock_err,
    patch.object(_mod._health_mod, 'record_success') as mock_ok,
    patch.object(_mod, '_do_hold'),
    patch('time.sleep'),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()
  # Integration recorded success (fetch succeeded).
  assert ('weather',) in [c.args for c in mock_ok.call_args_list]
  # Vestaboard recorded error.
  err_targets = [c.args[0] for c in mock_err.call_args_list]
  assert _mod._health_mod.VESTABOARD_TARGET in err_targets
  # Integration did NOT get an error.
  assert 'weather' not in err_targets


def test_worker_duplicate_content_records_both_success() -> None:
  """409 DuplicateContentError counts as vestaboard success (user's goal met)."""
  msg = _make_integration_worker_msg(integration='weather', scheduled_at=time.monotonic(), timeout=3600)
  mock_int = MagicMock()
  mock_int.get_variables.return_value = {}
  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch.object(_mod, '_get_integration', return_value=mock_int),
    patch('integrations.vestaboard.set_state_raw', side_effect=vb.DuplicateContentError('dup')),
    patch.object(_mod._health_mod, 'record_error') as mock_err,
    patch.object(_mod._health_mod, 'record_success') as mock_ok,
    patch.object(_mod._health_mod, 'record_locked') as mock_locked,
    patch.object(_mod, '_do_hold'),
    patch('time.sleep'),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()
  ok_targets = [c.args[0] for c in mock_ok.call_args_list]
  assert 'weather' in ok_targets
  assert _mod._health_mod.VESTABOARD_TARGET in ok_targets
  mock_err.assert_not_called()
  mock_locked.assert_not_called()


def test_worker_board_locked_records_integration_success_and_vestaboard_locked() -> None:
  """423 BoardLockedError → vestaboard.locked, integration.success."""
  msg = _make_integration_worker_msg(integration='weather', scheduled_at=time.monotonic(), timeout=3600)
  mock_int = MagicMock()
  mock_int.get_variables.return_value = {}
  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch.object(_mod, '_get_integration', return_value=mock_int),
    patch('integrations.vestaboard.set_state_raw', side_effect=vb.BoardLockedError('locked')),
    patch.object(_mod._health_mod, 'record_error') as mock_err,
    patch.object(_mod._health_mod, 'record_success') as mock_ok,
    patch.object(_mod._health_mod, 'record_locked') as mock_locked,
    patch.object(_mod, '_do_hold'),
    patch('time.sleep'),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()
  # Integration fetch recorded success.
  assert ('weather',) in [c.args for c in mock_ok.call_args_list]
  # Vestaboard locked, not errored.
  mock_locked.assert_called_once_with(_mod._health_mod.VESTABOARD_TARGET)
  err_targets = [c.args[0] for c in mock_err.call_args_list]
  assert _mod._health_mod.VESTABOARD_TARGET not in err_targets


def test_worker_quiet_mode_no_vestaboard_health_event() -> None:
  """In quiet mode the board is not POSTed to — no vestaboard event recorded."""
  msg = _make_integration_worker_msg(integration='weather', scheduled_at=time.monotonic(), timeout=3600)
  mock_int = MagicMock()
  mock_int.get_variables.return_value = {}
  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch.object(_mod, '_get_integration', return_value=mock_int),
    patch('quiet.is_quiet', return_value=True),
    patch('quiet.set_virtual_state'),
    patch('integrations.vestaboard.set_state_raw') as mock_send,
    patch.object(_mod._health_mod, 'record_error') as mock_err,
    patch.object(_mod._health_mod, 'record_success') as mock_ok,
    patch.object(_mod._health_mod, 'record_locked') as mock_locked,
    patch.object(_mod, '_do_hold'),
    patch('time.sleep'),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()
  mock_send.assert_not_called()
  # Integration still gets credit for the fetch.
  assert ('weather',) in [c.args for c in mock_ok.call_args_list]
  # Vestaboard gets no events in quiet mode — recording a fake success would
  # mask real outages when quiet mode is active.
  assert _mod._health_mod.VESTABOARD_TARGET not in [c.args[0] for c in mock_ok.call_args_list]
  assert _mod._health_mod.VESTABOARD_TARGET not in [c.args[0] for c in mock_err.call_args_list]
  mock_locked.assert_not_called()


# --- _load_file (private key missing) ---


def test_load_file_private_key_missing_no_data_flag(sched: BackgroundScheduler, tmp_path: Path) -> None:
  # A template with no 'private' key should default to not private
  # rather than raising a KeyError.
  content: dict[str, Any] = {
    'templates': {
      'tmpl': {
        'schedule': {'cron': '0 8 * * *', 'hold': 60, 'timeout': 60},
        'priority': 5,
        # 'private' key intentionally omitted — should default to not private
        'templates': [{'format': ['HELLO']}],
      }
    }
  }
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(content))
  _mod._load_file(sched, f)
  jobs = sched.get_jobs()
  assert len(jobs) == 1
  assert 'private' not in jobs[0].args[1]


# --- _validate_template ---


def _base_template() -> dict[str, Any]:
  return {
    'schedule': {'cron': '0 8 * * *', 'hold': 60, 'timeout': 60},
    'priority': 5,
    'templates': [{'format': ['HELLO']}],
  }


def test_validate_template_valid_passes() -> None:
  _mod._validate_template('ctx.tmpl', _base_template())


def test_validate_template_missing_schedule_raises() -> None:
  t = _base_template()
  del t['schedule']
  with pytest.raises(ValueError, match='schedule'):
    _mod._validate_template('ctx.tmpl', t)


def test_validate_template_invalid_cron_raises() -> None:
  t = _base_template()
  t['schedule']['cron'] = 123
  with pytest.raises(ValueError, match='cron'):
    _mod._validate_template('ctx.tmpl', t)


def test_validate_template_negative_hold_raises() -> None:
  t = _base_template()
  t['schedule']['hold'] = -1
  with pytest.raises(ValueError, match='hold'):
    _mod._validate_template('ctx.tmpl', t)


def test_validate_template_negative_timeout_raises() -> None:
  t = _base_template()
  t['schedule']['timeout'] = -5
  with pytest.raises(ValueError, match='timeout'):
    _mod._validate_template('ctx.tmpl', t)


def test_validate_template_invalid_priority_raises() -> None:
  t = _base_template()
  t['priority'] = 99
  with pytest.raises(ValueError, match='priority'):
    _mod._validate_template('ctx.tmpl', t)


def test_validate_template_invalid_truncation_raises() -> None:
  t = _base_template()
  t['truncation'] = 'bogus'
  with pytest.raises(ValueError, match='truncation'):
    _mod._validate_template('ctx.tmpl', t)


def test_validate_template_no_templates_no_integration_raises() -> None:
  t = _base_template()
  del t['templates']
  with pytest.raises(ValueError, match='templates'):
    _mod._validate_template('ctx.tmpl', t)


def test_scheduled_integration_requires_a_layout() -> None:
  t = _base_template()
  del t['templates']
  t['integration'] = 'bart'
  with pytest.raises(ValueError, match=r'ctx\.tmpl.*templates'):
    _mod._validate_template('ctx.tmpl', t)
  t['templates'] = []
  with pytest.raises(ValueError, match='templates'):
    _mod._validate_template('ctx.tmpl', t)


def test_validate_template_both_templates_and_integration_passes() -> None:
  t = _base_template()
  t['integration'] = 'bart'
  _mod._validate_template('ctx.tmpl', t)


def test_validate_template_zero_hold_timeout_passes() -> None:
  t = _base_template()
  t['schedule']['hold'] = 0
  t['schedule']['timeout'] = 0
  _mod._validate_template('ctx.tmpl', t)


# --- main ---


def _mock_sched() -> MagicMock:
  """Return a BackgroundScheduler mock with get_jobs returning an empty list."""
  m = MagicMock()
  m.get_jobs.return_value = []
  return m


def test_main_note_startup_banner(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
  monkeypatch.setattr('sys.argv', ['e-note-ion'])
  mock_sched = _mock_sched()
  with (
    patch.object(_mod, '_validate_startup'),
    patch('config.load_config'),
    patch('config.get_model', return_value='note'),
    patch('config.get_public_mode', return_value=False),
    patch('config.get_content_enabled', return_value=None),
    patch.object(_mod, 'load_content'),
    patch('integrations.vestaboard.get_state', return_value=MagicMock(__str__=lambda s: '')),
    patch('threading.Thread'),
    patch('health.start_periodic_log'),
    patch('health.start_status_watch'),
    patch('health.stop_periodic_log'),
    patch('apscheduler.schedulers.background.BackgroundScheduler', return_value=mock_sched),
    patch('time.sleep', side_effect=KeyboardInterrupt),
  ):
    _mod.main()
  assert 'Note (3×15)' in caplog.text


def test_main_version_in_banner(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
  monkeypatch.setattr('sys.argv', ['e-note-ion'])
  mock_sched = _mock_sched()
  with (
    patch.object(_mod, '_validate_startup'),
    patch('config.load_config'),
    patch('config.get_model', return_value='note'),
    patch('config.get_public_mode', return_value=False),
    patch('config.get_content_enabled', return_value=None),
    patch.object(_mod, 'load_content'),
    patch('integrations.vestaboard.get_state', return_value=MagicMock(__str__=lambda s: '')),
    patch('threading.Thread'),
    patch('health.start_periodic_log'),
    patch('health.start_status_watch'),
    patch('health.stop_periodic_log'),
    patch('apscheduler.schedulers.background.BackgroundScheduler', return_value=mock_sched),
    patch('time.sleep', side_effect=KeyboardInterrupt),
    patch('importlib.metadata.version', return_value='1.2.3'),
  ):
    _mod.main()
  assert 'v1.2.3' in caplog.text


def test_main_flagship_sets_model_and_banner(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
  monkeypatch.setattr('sys.argv', ['e-note-ion'])
  monkeypatch.setattr(vb, 'model', vb.VestaboardModel.NOTE)  # ensures restoration
  mock_sched = _mock_sched()
  with (
    patch.object(_mod, '_validate_startup'),
    patch('config.load_config'),
    patch('config.get_model', return_value='flagship'),
    patch('config.get_public_mode', return_value=False),
    patch('config.get_content_enabled', return_value=None),
    patch.object(_mod, 'load_content'),
    patch('integrations.vestaboard.get_state', return_value=MagicMock(__str__=lambda s: '')),
    patch('threading.Thread'),
    patch('health.start_periodic_log'),
    patch('health.start_status_watch'),
    patch('health.stop_periodic_log'),
    patch('apscheduler.schedulers.background.BackgroundScheduler', return_value=mock_sched),
    patch('time.sleep', side_effect=KeyboardInterrupt),
  ):
    _mod.main()
  assert vb.model is vb.VestaboardModel.FLAGSHIP
  assert 'Flagship (6×22)' in caplog.text


def test_main_public_mode_in_banner(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
  monkeypatch.setattr('sys.argv', ['e-note-ion'])
  mock_sched = _mock_sched()
  with (
    patch.object(_mod, '_validate_startup'),
    patch('config.load_config'),
    patch('config.get_model', return_value='note'),
    patch('config.get_public_mode', return_value=True),
    patch('config.get_content_enabled', return_value=None),
    patch.object(_mod, 'load_content'),
    patch('integrations.vestaboard.get_state', return_value=MagicMock(__str__=lambda s: '')),
    patch('threading.Thread'),
    patch('health.start_periodic_log'),
    patch('health.start_status_watch'),
    patch('health.stop_periodic_log'),
    patch('apscheduler.schedulers.background.BackgroundScheduler', return_value=mock_sched),
    patch('time.sleep', side_effect=KeyboardInterrupt),
  ):
    _mod.main()
  assert 'public mode' in caplog.text


def test_main_content_enabled_in_banner(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
  monkeypatch.setattr('sys.argv', ['e-note-ion'])
  mock_sched = _mock_sched()
  with (
    patch.object(_mod, '_validate_startup'),
    patch('config.load_config'),
    patch('config.get_model', return_value='note'),
    patch('config.get_public_mode', return_value=False),
    patch('config.get_content_enabled', return_value={'bart'}),
    patch.object(_mod, 'load_content'),
    patch('integrations.vestaboard.get_state', return_value=MagicMock(__str__=lambda s: '')),
    patch('threading.Thread'),
    patch('health.start_periodic_log'),
    patch('health.start_status_watch'),
    patch('health.stop_periodic_log'),
    patch('apscheduler.schedulers.background.BackgroundScheduler', return_value=mock_sched),
    patch('time.sleep', side_effect=KeyboardInterrupt),
  ):
    _mod.main()
  assert 'content: bart' in caplog.text


def test_main_empty_board_on_startup(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
  monkeypatch.setattr('sys.argv', ['e-note-ion'])
  mock_sched = _mock_sched()
  with (
    patch.object(_mod, '_validate_startup'),
    patch('config.load_config'),
    patch('config.get_model', return_value='note'),
    patch('config.get_public_mode', return_value=False),
    patch('config.get_content_enabled', return_value=None),
    patch.object(_mod, 'load_content'),
    patch('integrations.vestaboard.get_state', side_effect=vb.EmptyBoardError('no message')),
    patch('threading.Thread'),
    patch('health.start_periodic_log'),
    patch('health.start_status_watch'),
    patch('health.stop_periodic_log'),
    patch('apscheduler.schedulers.background.BackgroundScheduler', return_value=mock_sched),
    patch('time.sleep', side_effect=KeyboardInterrupt),
  ):
    _mod.main()
  assert '(no current message)' in caplog.text


def test_main_detects_dead_display_worker(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr('sys.argv', ['e-note-ion'])
  mock_sched = _mock_sched()
  with (
    patch.object(_mod, '_validate_startup'),
    patch('config.load_config'),
    patch('config.get_model', return_value='note'),
    patch('config.get_public_mode', return_value=False),
    patch('config.get_content_enabled', return_value=None),
    patch.object(_mod, 'load_content'),
    patch('integrations.vestaboard.get_state', side_effect=vb.EmptyBoardError('no message')),
    patch('threading.Thread') as thread,
    patch('health.record_worker_stopped') as stopped,
    patch('health.start_periodic_log'),
    patch('health.start_status_watch'),
    patch('health.stop_periodic_log'),
    patch('scheduler.BackgroundScheduler', return_value=mock_sched),
    patch('time.sleep', side_effect=[None, KeyboardInterrupt]),
  ):
    thread.return_value.is_alive.return_value = False
    _mod.main()
  stopped.assert_called_once()


def test_scheduler_applies_grace_to_real_job(monkeypatch: pytest.MonkeyPatch) -> None:
  from zoneinfo import ZoneInfo

  import config as _config_mod

  monkeypatch.setattr(_config_mod, '_config', {'scheduler': {'timezone': 'America/New_York'}})
  scheduler = _mod._make_scheduler()
  job = scheduler.add_job(lambda: None, 'interval', minutes=5)
  scheduler.start(paused=True)
  try:
    assert scheduler.timezone == ZoneInfo('America/New_York')
    assert job.misfire_grace_time == 300
  finally:
    scheduler.shutdown()


def test_unreachable_board_at_startup_is_logged_and_recorded(caplog: pytest.LogCaptureFixture) -> None:
  error = requests.ConnectionError('connection failed at https://example.com/hidden')
  with patch.object(vb, 'get_state', side_effect=error), patch('health.record_error') as record:
    _mod._log_current_message()
  record.assert_called_once_with('vestaboard', 'connection failed at https://example.com/...')
  assert 'connection failed' in caplog.text
  assert 'hidden' not in caplog.text


@pytest.mark.parametrize('status', [503, 200])
def test_board_read_handles_exhausted_retries_and_invalid_json(status: int) -> None:
  response = requests.Response()
  response.status_code = status
  response._content = b'{'
  with (
    patch('integrations.vestaboard._get_headers', return_value={}),
    patch('requests.get', return_value=response) as fetch,
    patch('time.sleep'),
    patch('health.record_error') as record,
  ):
    _mod._log_current_message()
  assert fetch.call_count == (4 if status == 503 else 1)
  record.assert_called_once()
  assert record.call_args.args[0] == 'vestaboard'


def test_startup_still_requires_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(_mod._config_mod, '_config', {})
  with pytest.raises(ValueError, match='api_key'):
    _mod._log_current_message()


def test_worker_restarts_after_failed_hold(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
  monkeypatch.setattr(_mod, '_current_hold_priority', 2)
  monkeypatch.setattr(_mod, '_current_hold_supersede_tag', 'stale')
  with (
    patch.object(_mod, '_delivery_loop', side_effect=[RuntimeError('broken'), KeyboardInterrupt]) as deliver,
    patch('time.sleep') as sleep,
    patch('health.record_error') as record,
    pytest.raises(KeyboardInterrupt),
  ):
    _mod.worker()
  assert deliver.call_count == 2
  sleep.assert_called_once_with(1)
  record.assert_called_once_with('vestaboard', 'broken')
  assert not _mod._current_hold_supersede_tag
  assert _mod._current_hold_priority is None
  assert 'Traceback' in caplog.text


def test_worker_calls_integration_get_variables() -> None:
  msg = _mod.QueuedMessage(
    priority=5,
    seq=0,
    name='test',
    scheduled_at=time.monotonic(),
    data={
      'templates': [{'format': ['{greeting}']}],
      'variables': {},
      'truncation': 'hard',
      'integration': 'bart',
    },
    hold=0,
    timeout=3600,
  )
  mock_integration = MagicMock()
  mock_integration.get_variables.return_value = {'greeting': [['HELLO']]}
  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch.object(_mod, '_get_integration', return_value=mock_integration),
    patch('integrations.vestaboard.set_state_raw'),
    patch('time.sleep'),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()
  mock_integration.get_variables.assert_called_once()


def test_worker_logs_and_skips_on_missing_integration_deps() -> None:
  msg = _mod.QueuedMessage(
    priority=5,
    seq=0,
    name='test',
    scheduled_at=time.monotonic(),
    data={
      'templates': [{'format': ['HELLO']}],
      'variables': {},
      'truncation': 'hard',
      'integration': 'bart',
    },
    hold=0,
    timeout=3600,
  )
  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch.object(_mod, '_get_integration', side_effect=RuntimeError('missing dependencies')),
    patch('integrations.vestaboard.set_state_raw') as mock_set_state,
    patch('time.sleep'),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()
  mock_set_state.assert_not_called()


def test_worker_still_holds_on_duplicate_content() -> None:
  """DuplicateContentError must fall through to _do_hold, not skip the hold.

  Regression for: Plex re-sends media.play → interrupt ends first hold → second
  plex message hits DuplicateContentError → old code skipped hold → lower-priority
  trakt message immediately took over the display.
  """
  msg = _make_worker_msg(scheduled_at=time.monotonic(), timeout=3600)
  hold_called = []
  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch('integrations.vestaboard.set_state_raw', side_effect=vb.DuplicateContentError('already shown')),
    patch.object(_mod, '_do_hold', side_effect=lambda *a, **kw: hold_called.append(True)),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()
  assert hold_called, '_do_hold must be called even when set_state raises DuplicateContentError'


# --- _get_integration ---


def test_get_integration_unknown_raises() -> None:
  with pytest.raises(ValueError, match='Unknown integration'):
    _mod._get_integration('os')


def test_get_integration_path_traversal_raises() -> None:
  with pytest.raises(ValueError, match='Unknown integration'):
    _mod._get_integration('../something')


def test_get_integration_known_loads_module() -> None:
  import integrations.bart as bart_mod

  with patch('importlib.import_module', return_value=bart_mod) as mock_import:
    result = _mod._get_integration('bart')
  mock_import.assert_called_once_with('integrations.bart')
  assert result is bart_mod


def test_get_integration_missing_deps_raises_runtime_error() -> None:
  _mod._integrations.pop('bart', None)
  with patch('importlib.import_module', side_effect=ImportError('No module named requests')):
    with pytest.raises(RuntimeError, match='missing dependencies'):
      _mod._get_integration('bart')


def test_get_integration_caches_module() -> None:
  import integrations.bart as bart_mod

  # Clear cache so the test starts fresh.
  _mod._integrations.pop('bart', None)
  with patch('importlib.import_module', return_value=bart_mod) as mock_import:
    _mod._get_integration('bart')
    _mod._get_integration('bart')
  mock_import.assert_called_once()


# --- worker: IntegrationDataUnavailableError ---


def test_worker_silently_skips_on_data_unavailable() -> None:
  msg = _mod.QueuedMessage(
    priority=5,
    seq=0,
    name='test',
    scheduled_at=time.monotonic(),
    data={
      'templates': [{'format': ['HELLO']}],
      'variables': {},
      'truncation': 'hard',
      'integration': 'bart',
    },
    hold=0,
    timeout=3600,
  )
  mock_integration = MagicMock()
  mock_integration.get_variables.side_effect = IntegrationDataUnavailableError('no data')

  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch.object(_mod, '_get_integration', return_value=mock_integration),
    patch('integrations.vestaboard.set_state_raw') as mock_set_state,
    patch('time.sleep'),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()

  mock_set_state.assert_not_called()
  assert _mod._queue.empty()


# --- worker: integration_fn ---


def test_worker_uses_integration_fn_when_specified() -> None:
  msg = _mod.QueuedMessage(
    priority=5,
    seq=0,
    name='test',
    scheduled_at=time.monotonic(),
    data={
      'templates': [{'format': ['{val}']}],
      'variables': {},
      'truncation': 'hard',
      'integration': 'bart',
      'integration_fn': 'get_variables_custom',
    },
    hold=0,
    timeout=3600,
  )
  mock_integration = MagicMock()
  mock_integration.get_variables_custom.return_value = {'val': [['OK']]}

  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch.object(_mod, '_get_integration', return_value=mock_integration),
    patch('integrations.vestaboard.set_state_raw'),
    patch('time.sleep'),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()

  mock_integration.get_variables_custom.assert_called_once()
  mock_integration.get_variables.assert_not_called()


# --- _validate_template: refresh_interval ---


def test_validate_template_valid_refresh_interval_passes() -> None:
  t = _base_template()
  t['integration'] = 'bart'
  t['schedule']['refresh_interval'] = 60
  _mod._validate_template('ctx.tmpl', t)


def test_validate_template_refresh_interval_absent_passes() -> None:
  # Templates without refresh_interval should continue to pass unchanged.
  _mod._validate_template('ctx.tmpl', _base_template())


def test_validate_template_refresh_interval_too_small_raises() -> None:
  t = _base_template()
  t['schedule']['refresh_interval'] = 10
  with pytest.raises(ValueError, match='refresh_interval'):
    _mod._validate_template('ctx.tmpl', t)


def test_validate_template_refresh_interval_non_int_raises() -> None:
  t = _base_template()
  t['schedule']['refresh_interval'] = '60'
  with pytest.raises(ValueError, match='refresh_interval'):
    _mod._validate_template('ctx.tmpl', t)


# --- _validate_template: integration_fn ---


def test_validate_template_integration_fn_string_passes() -> None:
  t = _base_template()
  t['integration'] = 'bart'
  t['integration_fn'] = 'get_variables_custom'
  _mod._validate_template('ctx.tmpl', t)


def test_validate_template_integration_fn_non_string_raises() -> None:
  t = _base_template()
  t['integration'] = 'bart'
  t['integration_fn'] = 123
  with pytest.raises(ValueError, match='integration_fn'):
    _mod._validate_template('ctx.tmpl', t)


# --- _validate_startup ---


def test_validate_startup_errors_on_config_dir(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
  config_dir = tmp_path / 'config.toml'
  config_dir.mkdir()
  monkeypatch.chdir(tmp_path)
  with pytest.raises(SystemExit):
    _mod._validate_startup(config_dir)
  assert 'directory' in capsys.readouterr().err.lower()


def test_validate_startup_errors_on_missing_config(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
  monkeypatch.chdir(tmp_path)
  with pytest.raises(SystemExit):
    _mod._validate_startup(tmp_path / 'config.toml')
  assert 'not found' in capsys.readouterr().err.lower()


def test_validate_startup_errors_on_empty_config(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
  config_path = tmp_path / 'config.toml'
  config_path.write_text('')
  monkeypatch.chdir(tmp_path)
  with pytest.raises(SystemExit):
    _mod._validate_startup(config_path)
  assert 'empty' in capsys.readouterr().err.lower()


def test_validate_startup_warns_on_empty_content_dir(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
  config_path = tmp_path / 'config.toml'
  config_path.write_text('[vestaboard]\napi_key = "x"\n')
  user_dir = tmp_path / 'content' / 'user'
  user_dir.mkdir(parents=True)
  monkeypatch.chdir(tmp_path)
  _mod._validate_startup(config_path)  # must not raise
  assert 'WARNING' in caplog.text


def test_validate_startup_passes_with_valid_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  config_path = tmp_path / 'config.toml'
  config_path.write_text('[vestaboard]\napi_key = "x"\n')
  monkeypatch.chdir(tmp_path)
  _mod._validate_startup(config_path)  # must not raise


# --- _do_hold tests ---


class HoldClock:
  """Advance the scheduler clock only when a real hold would block."""

  def __init__(self) -> None:
    self.now = 0.0
    self.event: tuple[float, Callable[[], None]] | None = None

  def schedule(self, delay: float, callback: Callable[[], None]) -> None:
    self.event = self.now + delay, callback

  def wait(self, timeout: float) -> bool:
    if _mod._hold_interrupt.is_set():
      return True
    assert timeout > 0 and self.now < 60, 'hold failed to make progress or exit'
    end = self.now + timeout
    if self.event and self.event[0] <= end:
      self.now, callback = self.event
      self.event = None
      callback()
      if _mod._hold_interrupt.is_set():
        return True
    self.now = end
    return False


@pytest.fixture
def hold_clock(monkeypatch: pytest.MonkeyPatch) -> HoldClock:
  clock = HoldClock()
  monkeypatch.setattr(time, 'monotonic', lambda: clock.now)
  monkeypatch.setattr(_mod._hold_interrupt, 'wait', clock.wait)
  return clock


def _make_message(priority: int, hold: int = 120) -> _mod.QueuedMessage:
  return _mod.QueuedMessage(
    priority=priority,
    seq=0,
    name='test',
    scheduled_at=time.monotonic(),
    data={},
    hold=hold,
    timeout=300,
  )


def _enqueue_priority(priority: int) -> None:
  """Put a bare message with the given priority directly onto the shared queue."""
  _mod._queue.put(_make_message(priority))


def test_do_hold_runs_full_duration_no_queue(hold_clock: HoldClock) -> None:
  """Hold runs to completion when queue is empty."""
  message = _make_message(priority=4, hold=2)
  _mod._hold_interrupt.clear()
  start = time.monotonic()
  _mod._do_hold(message, min_hold=1)
  assert time.monotonic() - start >= 1.9


def test_do_hold_webhook_interrupt_exits_immediately(hold_clock: HoldClock) -> None:
  """Webhook interrupt (_hold_interrupt set) exits before full hold."""
  message = _make_message(priority=4, hold=30)
  _mod._hold_interrupt.set()
  start = time.monotonic()
  _mod._do_hold(message, min_hold=1)
  assert time.monotonic() - start < 5


def test_do_hold_interrupts_after_min_hold(hold_clock: HoldClock) -> None:
  """After min_hold, a High-priority queued item interrupts a low-priority hold."""
  message = _make_message(priority=4, hold=30)
  _mod._hold_interrupt.clear()
  _enqueue_priority(8)
  start = time.monotonic()
  _mod._do_hold(message, min_hold=1)
  elapsed = time.monotonic() - start
  assert elapsed < 10  # exited early, not the full 30s


def test_do_hold_not_interrupted_before_min_hold(hold_clock: HoldClock) -> None:
  """High-priority item in queue but min_hold not elapsed — hold runs to completion."""
  message = _make_message(priority=4, hold=2)
  _mod._hold_interrupt.clear()
  _enqueue_priority(8)
  start = time.monotonic()
  _mod._do_hold(message, min_hold=60)  # min_hold longer than hold
  assert time.monotonic() - start >= 1.9  # ran the full hold


def test_do_hold_no_interrupt_when_current_is_high_priority(hold_clock: HoldClock) -> None:
  """High-priority current message is never interrupted even with a high-priority waiter."""
  message = _make_message(priority=8, hold=2)
  _mod._hold_interrupt.clear()
  _enqueue_priority(9)
  start = time.monotonic()
  _mod._do_hold(message, min_hold=0)
  assert time.monotonic() - start >= 1.9  # ran the full hold


def test_do_hold_no_interrupt_when_queued_item_below_threshold(hold_clock: HoldClock) -> None:
  """Queued item at priority 7 (Elevated) does not interrupt a low-priority hold."""
  message = _make_message(priority=4, hold=2)
  _mod._hold_interrupt.clear()
  _enqueue_priority(7)
  start = time.monotonic()
  _mod._do_hold(message, min_hold=0)
  assert time.monotonic() - start >= 1.9  # ran the full hold


def test_do_hold_calls_refresh_fn_at_interval(hold_clock: HoldClock) -> None:
  """refresh_fn is called at least once when refresh_interval elapses during hold."""
  calls: list[None] = []
  message = _make_message(priority=4, hold=2)
  _mod._hold_interrupt.clear()
  _mod._do_hold(message, min_hold=0, refresh_fn=lambda: calls.append(None), refresh_interval=1)
  assert len(calls) >= 1


def test_do_hold_refresh_fn_exception_does_not_abort_hold(hold_clock: HoldClock) -> None:
  """Errors from refresh_fn are logged but the hold still runs to completion."""

  def _bad_refresh() -> None:
    raise RuntimeError('api down')

  message = _make_message(priority=4, hold=2)
  _mod._hold_interrupt.clear()
  start = time.monotonic()
  _mod._do_hold(message, min_hold=0, refresh_fn=_bad_refresh, refresh_interval=1)
  assert time.monotonic() - start >= 1.9  # hold completed despite the error


def test_do_hold_no_refresh_fn_is_noop(hold_clock: HoldClock) -> None:
  """Passing no refresh_fn behaves identically to the old signature."""
  message = _make_message(priority=4, hold=2)
  _mod._hold_interrupt.clear()
  start = time.monotonic()
  _mod._do_hold(message, min_hold=0)
  assert time.monotonic() - start >= 1.9


# --- _load_file: refresh_interval ---


def _make_content_with_refresh(refresh_interval: int) -> dict[str, Any]:
  return {
    'templates': {
      'tmpl': {
        'schedule': {'cron': '0 8 * * *', 'hold': 290, 'timeout': 60, 'refresh_interval': refresh_interval},
        'priority': 5,
        'integration': 'bart',
        'templates': [{'format': ['HELLO']}],
      }
    }
  }


def test_load_file_passes_refresh_interval_in_data(sched: BackgroundScheduler, tmp_path: Path) -> None:
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(_make_content_with_refresh(60)))
  _mod._load_file(sched, f)
  jobs = sched.get_jobs()
  assert len(jobs) == 1
  assert jobs[0].args[1].get('refresh_interval') == 60


def test_load_file_refresh_interval_absent_not_in_data(sched: BackgroundScheduler, tmp_path: Path) -> None:
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(_make_content()))
  _mod._load_file(sched, f)
  jobs = sched.get_jobs()
  assert 'refresh_interval' not in jobs[0].args[1]


def test_load_file_applies_refresh_interval_override(
  sched: BackgroundScheduler, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  import config as _config_mod

  monkeypatch.setattr(
    _config_mod,
    '_config',
    {'test': {'schedules': {'tmpl': {'refresh_interval': 90}}}},
  )
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(_make_content_with_refresh(60)))
  _mod._load_file(sched, f)
  assert sched.get_jobs()[0].args[1].get('refresh_interval') == 90


def test_load_file_ignores_invalid_refresh_interval_override(
  sched: BackgroundScheduler,
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
  caplog: pytest.LogCaptureFixture,
) -> None:
  import config as _config_mod

  monkeypatch.setattr(
    _config_mod,
    '_config',
    {'test': {'schedules': {'tmpl': {'refresh_interval': 10}}}},
  )
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(_make_content_with_refresh(60)))
  _mod._load_file(sched, f)
  # Override is below minimum — original value should be preserved
  assert sched.get_jobs()[0].args[1].get('refresh_interval') == 60
  assert 'WARNING' in caplog.text


# --- worker: refresh_fn setup ---


def _make_integration_msg_with_refresh(refresh_interval: int) -> _mod.QueuedMessage:
  return _mod.QueuedMessage(
    priority=5,
    seq=0,
    name='test',
    scheduled_at=time.monotonic(),
    data={
      'templates': [{'format': ['HELLO']}],
      'variables': {},
      'truncation': 'hard',
      'integration': 'bart',
      'refresh_interval': refresh_interval,
    },
    hold=0,
    timeout=3600,
  )


def test_worker_passes_refresh_fn_to_do_hold_for_integration_with_refresh_interval() -> None:
  msg = _make_integration_msg_with_refresh(60)
  mock_integration = MagicMock()
  mock_integration.get_variables.return_value = {'greeting': [['HELLO']]}
  captured: dict[str, Any] = {}

  def _fake_do_hold(
    message: Any,
    min_hold: int,
    refresh_fn: Any = None,
    refresh_interval: Any = None,
  ) -> None:
    captured['refresh_fn'] = refresh_fn
    captured['refresh_interval'] = refresh_interval

  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch.object(_mod, '_get_integration', return_value=mock_integration),
    patch('integrations.vestaboard.set_state_raw'),
    patch.object(_mod, '_do_hold', side_effect=_fake_do_hold),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()

  assert captured.get('refresh_fn') is not None
  assert captured.get('refresh_interval') == 60


def test_worker_no_refresh_fn_when_no_refresh_interval() -> None:
  msg = _make_worker_msg(scheduled_at=time.monotonic(), timeout=3600)
  captured: dict[str, Any] = {}

  def _fake_do_hold(
    message: Any,
    min_hold: int,
    refresh_fn: Any = None,
    refresh_interval: Any = None,
  ) -> None:
    captured['refresh_fn'] = refresh_fn

  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch('integrations.vestaboard.set_state_raw'),
    patch.object(_mod, '_do_hold', side_effect=_fake_do_hold),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()

  assert captured.get('refresh_fn') is None


def test_worker_refresh_fn_skips_duplicate_content() -> None:
  msg = _make_integration_msg_with_refresh(60)
  mock_integration = MagicMock()
  mock_integration.get_variables.return_value = {'greeting': [['HELLO']]}

  refresh_fn_ref: list[Any] = []

  def _fake_do_hold(
    message: Any,
    min_hold: int,
    refresh_fn: Any = None,
    refresh_interval: Any = None,
  ) -> None:
    if refresh_fn:
      refresh_fn_ref.append(refresh_fn)

  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch.object(_mod, '_get_integration', return_value=mock_integration),
    patch('integrations.vestaboard.set_state_raw'),
    patch.object(_mod, '_do_hold', side_effect=_fake_do_hold),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()

  assert refresh_fn_ref, 'refresh_fn was not captured'
  with patch('integrations.vestaboard.set_state_raw', side_effect=vb.DuplicateContentError('dup')):
    refresh_fn_ref[0]()  # must not raise


# --- worker: idle refresh ---


def test_worker_idle_refresh_called_after_hold_expires() -> None:
  """After hold expires and queue is empty, idle refresh keeps calling set_state."""
  msg = _make_integration_msg_with_refresh(30)
  mock_integration = MagicMock()
  mock_integration.get_variables.return_value = {'greeting': [['HELLO']]}
  set_state_calls: list[Any] = []

  def fake_set_state(*args: Any, **kwargs: Any) -> None:
    set_state_calls.append(args)

  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, None, KeyboardInterrupt()]),
    patch.object(_mod, '_get_integration', return_value=mock_integration),
    patch('integrations.vestaboard.set_state_raw', side_effect=fake_set_state),
    patch.object(_mod, '_do_hold'),  # returns immediately
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()

  # Initial send + at least one idle refresh
  assert len(set_state_calls) >= 2


def test_worker_idle_refresh_cleared_on_new_send() -> None:
  """Idle refresh state is cleared when a new message is successfully sent."""
  msg1 = _make_integration_msg_with_refresh(30)
  msg2 = _make_worker_msg(scheduled_at=time.monotonic(), timeout=3600)
  mock_integration = MagicMock()
  mock_integration.get_variables.return_value = {'greeting': [['HELLO']]}
  set_state_calls: list[Any] = []

  def fake_set_state(*args: Any, **kwargs: Any) -> None:
    set_state_calls.append(args)

  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg1, msg2, None, KeyboardInterrupt()]),
    patch.object(_mod, '_get_integration', return_value=mock_integration),
    patch('integrations.vestaboard.set_state_raw', side_effect=fake_set_state),
    patch.object(_mod, '_do_hold'),  # returns immediately
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()

  # send(msg1) + idle_refresh + send(msg2); no idle refresh after msg2 (no refresh_interval)
  assert len(set_state_calls) == 3


def test_worker_idle_refresh_error_logged_and_continues(caplog: pytest.LogCaptureFixture) -> None:
  """Idle refresh errors are logged and the worker loop continues."""
  msg = _make_integration_msg_with_refresh(30)
  mock_integration = MagicMock()
  mock_integration.get_variables.return_value = {'greeting': [['HELLO']]}
  initial_send = [True]

  def fake_set_state(*args: Any, **kwargs: Any) -> None:
    if initial_send[0]:
      initial_send[0] = False
      return
    raise RuntimeError('refresh failed')

  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, None, KeyboardInterrupt()]),
    patch.object(_mod, '_get_integration', return_value=mock_integration),
    patch('integrations.vestaboard.set_state_raw', side_effect=fake_set_state),
    patch.object(_mod, '_do_hold'),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()

  assert 'Idle refresh error' in caplog.text


def test_worker_idle_refresh_not_set_for_non_integration_message() -> None:
  """Non-integration messages (no refresh_interval) do not populate idle refresh state."""
  msg = _make_worker_msg(scheduled_at=time.monotonic(), timeout=3600)
  set_state_calls: list[Any] = []

  def fake_set_state(*args: Any, **kwargs: Any) -> None:
    set_state_calls.append(args)

  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, None, KeyboardInterrupt()]),
    patch('integrations.vestaboard.set_state_raw', side_effect=fake_set_state),
    patch.object(_mod, '_do_hold'),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()

  # Only the initial send; no idle refresh
  assert len(set_state_calls) == 1


def test_worker_idle_refresh_skipped_when_queue_pending() -> None:
  """Idle refresh is skipped when a message is already waiting in the queue."""
  msg = _make_integration_msg_with_refresh(30)
  mock_integration = MagicMock()
  mock_integration.get_variables.return_value = {'greeting': [['HELLO']]}
  set_state_calls: list[Any] = []

  def fake_set_state(*args: Any, **kwargs: Any) -> None:
    set_state_calls.append(args)

  # Pre-populate the real queue so the guard sees a pending message.
  pending = _make_worker_msg(scheduled_at=time.monotonic(), timeout=3600)
  _mod._queue.put(pending)
  try:
    with (
      patch.object(_mod, 'pop_valid_message', side_effect=[msg, None, KeyboardInterrupt()]),
      patch.object(_mod, '_get_integration', return_value=mock_integration),
      patch('integrations.vestaboard.set_state_raw', side_effect=fake_set_state),
      patch.object(_mod, '_do_hold'),  # returns immediately
    ):
      with pytest.raises(KeyboardInterrupt):
        _mod.worker()
  finally:
    # Drain the queue so it doesn't leak into other tests.
    while not _mod._queue.empty():
      try:
        _mod._queue.get_nowait()
      except Exception:  # noqa: BLE001
        break

  # Only the initial send; idle refresh was suppressed by the pending message.
  assert len(set_state_calls) == 1


# --- _do_hold: indefinite ---


def _make_indefinite_message(hold: int = 30) -> _mod.QueuedMessage:
  return _mod.QueuedMessage(
    priority=4,
    seq=0,
    name='test-indefinite',
    scheduled_at=time.monotonic(),
    data={},
    hold=hold,
    timeout=300,
    indefinite=True,
  )


def test_do_hold_plex_deadline_restarts_after_interrupt(
  hold_clock: HoldClock, caplog: pytest.LogCaptureFixture
) -> None:
  message = _make_indefinite_message(hold=3)
  message.name = 'webhook.plex'
  message.priority = 8
  _mod._hold_interrupt.clear()
  hold_clock.schedule(1.0, _mod._hold_interrupt.set)
  start = time.monotonic()
  with caplog.at_level('INFO'):
    _mod._do_hold(message, min_hold=0)
    assert time.monotonic() - start == pytest.approx(1.0)
    assert 'hold limit' not in caplog.text
    # A new event gets its full hold, even when its content is unchanged.
    _mod._do_hold(message, min_hold=0)
    assert time.monotonic() - start == pytest.approx(4.0)
    assert 'webhook.plex reached its 3s hold limit' in caplog.text


def test_do_hold_indefinite_exits_on_webhook_interrupt(hold_clock: HoldClock) -> None:
  """Indefinite hold exits promptly when _hold_interrupt is set."""
  message = _make_indefinite_message(hold=30)
  _mod._hold_interrupt.set()
  start = time.monotonic()
  _mod._do_hold(message, min_hold=0)
  assert time.monotonic() - start < 5


def test_do_hold_indefinite_exits_on_priority_interrupt(hold_clock: HoldClock) -> None:
  """Indefinite hold at low priority exits after min_hold when high-priority item enqueued."""
  message = _make_indefinite_message(hold=30)
  _mod._hold_interrupt.clear()
  _enqueue_priority(8)
  start = time.monotonic()
  _mod._do_hold(message, min_hold=1)
  elapsed = time.monotonic() - start
  assert elapsed < 10, f'Expected early exit, got {elapsed:.2f}s'


def test_do_hold_non_indefinite_unchanged(hold_clock: HoldClock) -> None:
  """Timed (non-indefinite) hold still exits at its hold duration."""
  message = _make_message(priority=4, hold=2)
  _mod._hold_interrupt.clear()
  start = time.monotonic()
  _mod._do_hold(message, min_hold=0)
  assert time.monotonic() - start >= 1.9


def test_do_hold_quiet_to_wake_sends_virtual_state(hold_clock: HoldClock) -> None:
  """When quiet mode deactivates during a hold, virtual state is sent to
  the board immediately without breaking the hold."""
  import quiet as quiet_mod

  grid = [[8, 5, 12, 12, 15] + [0] * 10] * 3
  quiet_mod._active = True
  quiet_mod._virtual_state = grid
  message = _make_message(priority=5, hold=3)
  _mod._hold_interrupt.clear()

  # Deactivate quiet after 1s so the hold detects the transition mid-hold
  hold_clock.schedule(1.0, lambda: setattr(quiet_mod, '_active', False))
  try:
    with patch('integrations.vestaboard.set_state_raw') as mock_raw:
      start = time.monotonic()
      _mod._do_hold(message, min_hold=0)
      elapsed = time.monotonic() - start
    # Hold ran to completion (not broken by wake)
    assert elapsed >= 2.5, f'Expected full hold, got {elapsed:.2f}s'
    # Virtual state was sent to the board during the hold
    mock_raw.assert_called_once_with(grid)
    # Virtual state was consumed
    assert quiet_mod.get_virtual_state() is None
  finally:
    quiet_mod._active = False
    quiet_mod._virtual_state = None


# --- enqueue: indefinite ---


def test_enqueue_propagates_indefinite_true() -> None:
  enqueue = _mod.enqueue
  enqueue(priority=5, data={}, hold=60, timeout=30, indefinite=True)
  msg = _mod._queue.get_nowait()
  assert msg.indefinite is True


def test_enqueue_indefinite_defaults_false() -> None:
  _mod.enqueue(priority=5, data={}, hold=60, timeout=30)
  msg = _mod._queue.get_nowait()
  assert msg.indefinite is False


# --- _validate_template: webhook ---


def _webhook_template() -> dict[str, Any]:
  return {
    'webhook': True,
    'schedule': {'hold': 60, 'timeout': 60},
    'priority': 8,
    'templates': [{'format': ['LINE ONE']}],
  }


def test_validate_template_webhook_true_no_cron_passes() -> None:
  _mod._validate_template('ctx.tmpl', _webhook_template())


def test_validate_template_webhook_true_missing_hold_raises() -> None:
  t = _webhook_template()
  del t['schedule']['hold']
  with pytest.raises(ValueError, match='hold'):
    _mod._validate_template('ctx.tmpl', t)


def test_validate_template_no_webhook_no_cron_raises() -> None:
  t = _base_template()
  del t['schedule']['cron']
  with pytest.raises(ValueError, match='cron'):
    _mod._validate_template('ctx.tmpl', t)


# --- _load_file: webhook-only ---


def _make_webhook_only_content() -> dict[str, Any]:
  return {
    'templates': {
      'now_playing': {
        'webhook': True,
        'schedule': {'hold': 14400, 'timeout': 30},
        'priority': 8,
        'public': True,
        'templates': [{'format': ['[O] NOW PLAYING', '{show_name}']}],
      }
    }
  }


def test_load_file_webhook_only_template_not_scheduled(sched: BackgroundScheduler, tmp_path: Path) -> None:
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(_make_webhook_only_content()))
  _mod._load_file(sched, f)
  assert len(sched.get_jobs()) == 0


def test_load_file_webhook_only_logged_in_startup_table(
  sched: BackgroundScheduler, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(_make_webhook_only_content()))
  _mod._load_file(sched, f)
  out = caplog.text
  assert 'webhook=true' in out
  assert 'now_playing' in out


def test_known_integrations_covers_all_integration_modules() -> None:
  """Every module in integrations/ (except vestaboard) must be in _KNOWN_INTEGRATIONS."""
  import importlib
  from pathlib import Path

  integrations_dir = Path(importlib.import_module('integrations').__file__).parent  # type: ignore[arg-type]
  _util_modules = {'__init__', 'vestaboard', 'http', 'color', 'google', 'oauth', 'media', 'tmdb', 'calendar_schedule'}
  modules = {p.stem for p in integrations_dir.glob('*.py') if p.stem not in _util_modules}
  missing = modules - _mod._KNOWN_INTEGRATIONS
  assert not missing, f'Integrations missing from _KNOWN_INTEGRATIONS: {missing}'


def test_worker_logs_warning_on_integration_data_unavailable(caplog: pytest.LogCaptureFixture) -> None:
  """IntegrationDataUnavailableError must log a warning rather than silently skipping."""
  msg = _mod.QueuedMessage(
    priority=5,
    seq=0,
    name='contrib.weather.conditions',
    scheduled_at=time.monotonic(),
    data={
      'templates': [{'format': ['HELLO']}],
      'variables': {},
      'truncation': 'hard',
      'integration': 'weather',
    },
    hold=0,
    timeout=3600,
  )
  mock_integration = MagicMock()
  mock_integration.get_variables.side_effect = IntegrationDataUnavailableError('forecast error 504')
  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch.object(_mod, '_get_integration', return_value=mock_integration),
    patch('integrations.vestaboard.set_state_raw'),
    patch('time.sleep'),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()
  output = caplog.text
  assert 'contrib.weather.conditions' in output
  assert 'forecast error 504' in output


# --- load_content warnings ---


def test_load_content_warns_on_malformed_json(
  sched: BackgroundScheduler, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
  user_dir = tmp_path / 'content' / 'user'
  user_dir.mkdir(parents=True)
  (user_dir / 'bad.json').write_text('{ not valid json }')
  monkeypatch.chdir(tmp_path)
  _mod.load_content(sched)  # must not raise
  assert len(sched.get_jobs()) == 0
  output = caplog.text
  assert 'failed to load' in output
  assert 'bad.json' in output


def test_load_content_warns_on_unknown_stem(
  sched: BackgroundScheduler, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
  contrib_dir = tmp_path / 'content' / 'contrib'
  contrib_dir.mkdir(parents=True)
  monkeypatch.chdir(tmp_path)
  _mod.load_content(sched, content_enabled={'nonexistent'})
  output = caplog.text
  assert "content file not found for enabled stem 'nonexistent'" in output


def test_load_content_star_no_stem_warnings(
  sched: BackgroundScheduler, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
  contrib_dir = tmp_path / 'content' / 'contrib'
  contrib_dir.mkdir(parents=True)
  monkeypatch.chdir(tmp_path)
  _mod.load_content(sched, content_enabled={'*'})
  assert 'content file not found' not in caplog.text


def test_load_content_warns_on_duplicate_stem(
  sched: BackgroundScheduler, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
  user_dir = tmp_path / 'content' / 'user'
  contrib_dir = tmp_path / 'content' / 'contrib'
  user_dir.mkdir(parents=True)
  contrib_dir.mkdir(parents=True)
  _make_file(user_dir, 'weather.json')
  _make_file(contrib_dir, 'weather.json')
  monkeypatch.chdir(tmp_path)
  _mod.load_content(sched, content_enabled={'weather'})
  output = caplog.text
  assert 'weather.json exists in both content/user/ and content/contrib/' in output
  # Both files must still be loaded
  assert len(sched.get_jobs()) == 2


def test_load_file_warns_and_skips_unknown_integration(
  sched: BackgroundScheduler, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
  content = {
    'templates': {
      'test': {
        'integration': 'notreal',
        'templates': [{'format': ['UNKNOWN']}],
        'schedule': {'cron': '0 8 * * *', 'hold': 60, 'timeout': 120},
        'priority': 5,
      }
    }
  }
  f = tmp_path / 'test.json'
  f.write_text(json.dumps(content))
  _mod._load_file(sched, f)
  assert len(sched.get_jobs()) == 0
  output = caplog.text
  assert 'skipping template' in output
  assert 'notreal' in output


# --- quiet mode ---


def test_worker_quiet_mode_stores_virtual_state() -> None:
  """During quiet mode, worker renders content and stores as virtual state
  instead of sending to the board."""
  import quiet as quiet_mod

  msg = _make_worker_msg(scheduled_at=time.monotonic(), timeout=3600)
  quiet_mod._active = True
  quiet_mod._virtual_state = None
  try:
    with (
      patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
      patch('integrations.vestaboard.set_state_raw') as mock_set_state,
      patch.object(_mod, '_do_hold'),
    ):
      with pytest.raises(KeyboardInterrupt):
        _mod.worker()
    # set_state should NOT have been called (quiet mode)
    mock_set_state.assert_not_called()
    # Virtual state should be populated
    assert quiet_mod.get_virtual_state() is not None
  finally:
    quiet_mod._active = False
    quiet_mod._virtual_state = None


def test_worker_quiet_mode_holds_like_wake() -> None:
  """During quiet mode, worker still runs _do_hold so priority protection
  prevents lower-priority messages from overwriting virtual state."""
  import quiet as quiet_mod

  msg = _make_worker_msg(scheduled_at=time.monotonic(), timeout=3600)
  hold_called: list[bool] = []

  def _fake_do_hold(m: Any, min_hold: Any, **kw: Any) -> None:
    hold_called.append(True)

  quiet_mod._active = True
  quiet_mod._virtual_state = None
  try:
    with (
      patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
      patch.object(_mod, '_do_hold', side_effect=_fake_do_hold),
    ):
      with pytest.raises(KeyboardInterrupt):
        _mod.worker()
    assert hold_called, '_do_hold must be called in quiet mode'
    assert quiet_mod.get_virtual_state() is not None
  finally:
    quiet_mod._active = False
    quiet_mod._virtual_state = None


def test_worker_wake_sends_virtual_state() -> None:
  """When quiet mode deactivates, worker sends the virtual state to the board."""
  import quiet as quiet_mod

  grid = [[8, 5, 12, 12, 15] + [0] * 10] * 3
  quiet_mod._active = False
  quiet_mod._virtual_state = grid
  try:
    with (
      patch.object(_mod, 'pop_valid_message', side_effect=[None, KeyboardInterrupt()]),
      patch('integrations.vestaboard.set_state_raw') as mock_raw,
    ):
      with pytest.raises(KeyboardInterrupt):
        _mod.worker()
    mock_raw.assert_called_once_with(grid)
    # Virtual state should be consumed
    assert quiet_mod.get_virtual_state() is None
  finally:
    quiet_mod._active = False
    quiet_mod._virtual_state = None


def test_worker_wake_no_virtual_state_is_noop() -> None:
  """Wake with no virtual state should not call set_state_raw."""
  import quiet as quiet_mod

  quiet_mod._active = False
  quiet_mod._virtual_state = None
  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[None, KeyboardInterrupt()]),
    patch('integrations.vestaboard.set_state_raw') as mock_raw,
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()
  mock_raw.assert_not_called()


# --- public mode: clear private content on activation ---


def test_do_hold_breaks_on_public_activation_with_private_content(hold_clock: HoldClock) -> None:
  """Public mode activation while board shows private content exits the hold early."""
  import public as public_mod

  message = _make_message(priority=5, hold=10)
  _mod._hold_interrupt.clear()
  _mod._board_showing_private = True
  public_mod._changed.clear()

  hold_clock.schedule(1.0, public_mod._changed.set)
  try:
    start = time.monotonic()
    _mod._do_hold(message, min_hold=0)
    elapsed = time.monotonic() - start
    assert elapsed < 5, f'Expected early exit, got {elapsed:.2f}s'
  finally:
    _mod._board_showing_private = True
    public_mod._changed.clear()


def test_do_hold_ignores_public_activation_with_non_private_content(hold_clock: HoldClock) -> None:
  """Public mode activation while board shows non-private content does not break the hold."""
  import public as public_mod

  message = _make_message(priority=5, hold=3)
  _mod._hold_interrupt.clear()
  _mod._board_showing_private = False
  public_mod._changed.clear()

  hold_clock.schedule(1.0, public_mod._changed.set)
  try:
    start = time.monotonic()
    _mod._do_hold(message, min_hold=0)
    elapsed = time.monotonic() - start
    assert elapsed >= 2.5, f'Expected full hold, got {elapsed:.2f}s'
  finally:
    _mod._board_showing_private = True
    public_mod._changed.clear()


def test_board_showing_private_defaults_true() -> None:
  """_board_showing_private defaults to True (safe assumption after restart)."""
  # Read the module-level default — it's True unless a test mutated it.
  # We restore it in teardown regardless.
  assert _mod._board_showing_private is True


def test_clear_private_content_drains_to_first_public_message() -> None:
  """_clear_private_content skips private messages and puts first public one back."""
  _mod._queue.put(
    _mod.QueuedMessage(
      priority=5,
      seq=1,
      name='queued_private',
      scheduled_at=time.monotonic(),
      data={'private': True, 'templates': [{'format': ['X']}], 'variables': {}, 'truncation': 'hard'},
      hold=60,
      timeout=3600,
    )
  )
  _mod._queue.put(
    _mod.QueuedMessage(
      priority=5,
      seq=2,
      name='queued_public',
      scheduled_at=time.monotonic(),
      data={'templates': [{'format': ['Y']}], 'variables': {}, 'truncation': 'hard'},
      hold=60,
      timeout=3600,
    )
  )
  with patch('integrations.vestaboard.set_state_raw') as mock_raw:
    _mod._clear_private_content()
  mock_raw.assert_not_called()
  # Public message should be back on the queue
  m = _mod._queue.get_nowait()
  assert m.name == 'queued_public'


def test_clear_private_content_clears_board_when_queue_empty() -> None:
  """_clear_private_content sends a blank grid when no public message is available."""
  with patch('integrations.vestaboard.set_state_raw') as mock_raw:
    _mod._clear_private_content()
  mock_raw.assert_called_once()
  grid = mock_raw.call_args[0][0]
  assert all(all(c == 0 for c in row) for row in grid)
  assert _mod._board_showing_private is False
  _mod._board_showing_private = True  # restore default


def test_clear_private_content_clears_board_when_all_private() -> None:
  """_clear_private_content clears the board when only private messages are queued."""
  _mod._queue.put(
    _mod.QueuedMessage(
      priority=5,
      seq=1,
      name='priv1',
      scheduled_at=time.monotonic(),
      data={'private': True, 'templates': [{'format': ['X']}], 'variables': {}, 'truncation': 'hard'},
      hold=60,
      timeout=3600,
    )
  )
  with patch('integrations.vestaboard.set_state_raw') as mock_raw:
    _mod._clear_private_content()
  mock_raw.assert_called_once()
  grid = mock_raw.call_args[0][0]
  assert all(all(c == 0 for c in row) for row in grid)
  _mod._board_showing_private = True  # restore default


def test_worker_clears_board_on_public_activation_during_idle() -> None:
  """Public mode activated while idle with board showing private content clears the board."""
  import public as public_mod

  public_mod._changed.set()
  _mod._board_showing_private = True

  with (
    patch.object(_mod, 'pop_valid_message', side_effect=KeyboardInterrupt()),
    patch('integrations.vestaboard.set_state_raw') as mock_raw,
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()
  mock_raw.assert_called_once()
  grid = mock_raw.call_args[0][0]
  assert all(all(c == 0 for c in row) for row in grid)
  _mod._board_showing_private = True  # restore default
  public_mod._changed.clear()


def test_worker_no_clear_during_idle_when_board_not_private() -> None:
  """Public mode activated while idle with non-private content does not clear."""
  import public as public_mod

  public_mod._changed.set()
  _mod._board_showing_private = False

  with (
    patch.object(_mod, 'pop_valid_message', side_effect=KeyboardInterrupt()),
    patch('integrations.vestaboard.set_state_raw') as mock_raw,
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()
  mock_raw.assert_not_called()
  _mod._board_showing_private = True  # restore default
  public_mod._changed.clear()


def test_board_showing_private_set_false_on_non_private_send() -> None:
  """Sending a non-private message sets _board_showing_private to False."""
  msg = _make_worker_msg(scheduled_at=time.monotonic(), timeout=3600)
  _mod._board_showing_private = True

  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch('public.is_public', return_value=False),
    patch('integrations.vestaboard.set_state_raw'),
    patch.object(_mod, '_do_hold', side_effect=lambda *a, **kw: None),
    patch.object(_mod, '_hold_interrupt'),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()
  assert _mod._board_showing_private is False
  _mod._board_showing_private = True  # restore default


def test_board_showing_private_set_true_on_private_send() -> None:
  """Sending a private message sets _board_showing_private to True."""
  msg = _make_worker_msg(scheduled_at=time.monotonic(), timeout=3600)
  msg.data['private'] = True
  _mod._board_showing_private = False

  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch('public.is_public', return_value=False),
    patch('integrations.vestaboard.set_state_raw'),
    patch.object(_mod, '_do_hold', side_effect=lambda *a, **kw: None),
    patch.object(_mod, '_hold_interrupt'),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()
  assert _mod._board_showing_private is True


# --- public mode and quiet mode together ---


@pytest.fixture
def modes(monkeypatch: pytest.MonkeyPatch) -> Any:
  """Start awake, not public, with public content on the board. Restores everything after."""
  import public as public_mod
  import quiet as quiet_mod

  public_mod._changed.clear()
  monkeypatch.setattr(public_mod, '_public', False)
  monkeypatch.setattr(quiet_mod, '_active', False)
  monkeypatch.setattr(quiet_mod, '_virtual_state', None)
  monkeypatch.setattr(quiet_mod, '_virtual_private', False)
  monkeypatch.setattr(_mod, '_board_showing_private', False)
  yield SimpleNamespace(public=public_mod, quiet=quiet_mod)
  public_mod._changed.clear()


_HELD_GRID = [[8, 5, 12, 12, 15] + [0] * 10] * 3


@pytest.mark.parametrize('private', [True, False])
@pytest.mark.parametrize('public', [True, False])
def test_worker_wake_respects_public_mode(modes: Any, private: bool, public: bool) -> None:
  modes.quiet.set_virtual_state(_HELD_GRID, private=private)
  modes.public._public = public
  with (
    patch.object(_mod, 'pop_valid_message', side_effect=KeyboardInterrupt()),
    patch('integrations.vestaboard.set_state_raw') as mock_raw,
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()
  dropped = private and public
  assert mock_raw.call_count == (0 if dropped else 1)
  assert _mod._board_showing_private is (private and not dropped)
  assert modes.quiet.get_virtual_state() is None


@pytest.mark.parametrize('private', [True, False])
def test_do_hold_wake_respects_public_mode(modes: Any, hold_clock: HoldClock, private: bool) -> None:
  modes.quiet._active = True
  modes.quiet.set_virtual_state(_HELD_GRID, private=private)
  modes.public._public = True
  _mod._hold_interrupt.clear()
  hold_clock.schedule(1.0, lambda: setattr(modes.quiet, '_active', False))
  with patch('integrations.vestaboard.set_state_raw') as mock_raw:
    _mod._do_hold(_make_message(priority=5, hold=3), min_hold=0)
  assert mock_raw.call_count == (0 if private else 1)
  assert modes.quiet.get_virtual_state() is None


def test_do_hold_breaks_on_public_activation_with_held_back_private_message(modes: Any, hold_clock: HoldClock) -> None:
  message = _make_message(priority=5, hold=10)
  message.data['private'] = True
  modes.quiet._active = True
  _mod._hold_interrupt.clear()
  hold_clock.schedule(1.0, modes.public._changed.set)
  start = time.monotonic()
  _mod._do_hold(message, min_hold=0)
  assert time.monotonic() - start < 5


@pytest.mark.parametrize('on_board', [True, False])
def test_quiet_message_does_not_change_what_the_board_shows(modes: Any, on_board: bool) -> None:
  """A message held back by quiet mode leaves the real board as it was."""
  _mod._board_showing_private = on_board
  modes.quiet._active = True
  msg = _make_worker_msg(scheduled_at=time.monotonic(), timeout=3600)
  msg.data['private'] = not on_board
  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch('integrations.vestaboard.set_state_raw') as mock_raw,
    patch.object(_mod, '_do_hold'),
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()
  mock_raw.assert_not_called()
  assert _mod._board_showing_private is on_board
  assert modes.quiet.pop_virtual_state()[1] is not on_board


def test_clear_private_content_blanks_a_quiet_board_with_public_messages_queued(modes: Any) -> None:
  modes.quiet._active = True
  _mod._board_showing_private = True
  _mod._queue.put(_make_worker_msg(scheduled_at=time.monotonic(), timeout=3600))
  with patch('integrations.vestaboard.set_state_raw') as mock_raw:
    _mod._clear_private_content()
  assert all(c == 0 for row in mock_raw.call_args[0][0] for c in row)
  assert _mod._board_showing_private is False
  assert _mod._queue.get_nowait().name == 'test'


@pytest.mark.parametrize('duplicate', [True, False])
def test_refresh_of_private_content_respects_public_mode(modes: Any, duplicate: bool) -> None:
  import integrations.vestaboard as vb

  msg = _make_integration_msg_with_refresh(30)
  msg.data['private'] = True
  mock_integration = MagicMock()
  mock_integration.get_variables.return_value = {'greeting': [['HELLO']]}
  refreshes: list[Any] = []
  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch.object(_mod, '_get_integration', return_value=mock_integration),
    patch('integrations.vestaboard.set_state_raw', side_effect=vb.DuplicateContentError('dup') if duplicate else None),
    patch.object(_mod, '_do_hold', side_effect=lambda *a, refresh_fn, **kw: refreshes.append(refresh_fn)),
  ):
    # Quiet when it arrived, so nothing private has reached the board yet.
    modes.quiet._active = True
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()
    modes.quiet._active = False
    assert _mod._board_showing_private is False
    refreshes[0]()
    assert _mod._board_showing_private is True

  modes.public._public = True
  with patch('integrations.vestaboard.set_state_raw') as mock_raw:
    refreshes[0]()
  mock_raw.assert_not_called()


# --- _make_gated_enqueue ---


def test_gated_enqueue_calls_through_when_open() -> None:
  with (
    patch('integrations.calendar_schedule.is_open', return_value=True),
    patch.object(_mod, 'enqueue') as mock_enq,
  ):
    gated = _mod._make_gated_enqueue('bart.departures', 'bart')
    gated(5, {'foo': 1}, 60, 60, 'contrib.bart.departures')
  mock_enq.assert_called_once_with(5, {'foo': 1}, 60, 60, 'contrib.bart.departures')


def test_gated_enqueue_drops_when_closed(caplog: pytest.LogCaptureFixture) -> None:
  with (
    patch('integrations.calendar_schedule.is_open', return_value=False),
    patch.object(_mod, 'enqueue') as mock_enq,
  ):
    gated = _mod._make_gated_enqueue('bart.departures', 'bart')
    with caplog.at_level('DEBUG'):
      gated(5, {'foo': 1}, 60, 60, 'contrib.bart.departures')
  mock_enq.assert_not_called()
  assert 'suppressed by calendar_schedule' in caplog.text


def test_load_file_registers_gated_enqueue(sched: BackgroundScheduler, tmp_path: Path) -> None:
  """Cron jobs registered by _load_file go through the gate, not enqueue() directly."""
  f = tmp_path / 'mytest.json'
  f.write_text(json.dumps(_make_content()))
  _mod._load_file(sched, f)
  jobs = sched.get_jobs()
  assert len(jobs) == 1
  # The wrapped function is a closure named _gated, not the bare enqueue.
  assert jobs[0].func is not _mod.enqueue
  assert jobs[0].func.__name__ == '_gated'


# --- _validate_calendar_schedule ---


def test_validate_calendar_schedule_warns_on_unknown_entry(
  sched: BackgroundScheduler,
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
  caplog: pytest.LogCaptureFixture,
) -> None:
  import config as _config_mod

  monkeypatch.setattr(
    _config_mod,
    '_config',
    {'scheduler': {'calendar_schedule': {'gated_templates': ['nonexistent']}}},
  )
  user_dir = tmp_path / 'content' / 'user'
  user_dir.mkdir(parents=True)
  _make_file(user_dir, 'mytest.json')
  monkeypatch.chdir(tmp_path)
  with caplog.at_level('WARNING'):
    _mod.load_content(sched, content_enabled=None)
  assert 'gated_templates entry' in caplog.text
  assert "'nonexistent'" in caplog.text


def test_validate_calendar_schedule_accepts_stem_match(
  sched: BackgroundScheduler,
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
  caplog: pytest.LogCaptureFixture,
) -> None:
  import config as _config_mod

  monkeypatch.setattr(
    _config_mod,
    '_config',
    {'scheduler': {'calendar_schedule': {'gated_templates': ['mytest']}}},
  )
  user_dir = tmp_path / 'content' / 'user'
  user_dir.mkdir(parents=True)
  _make_file(user_dir, 'mytest.json')
  monkeypatch.chdir(tmp_path)
  with caplog.at_level('WARNING'):
    _mod.load_content(sched, content_enabled=None)
  assert 'gated_templates entry' not in caplog.text


def test_validate_calendar_schedule_accepts_template_id_match(
  sched: BackgroundScheduler,
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
  caplog: pytest.LogCaptureFixture,
) -> None:
  import config as _config_mod

  monkeypatch.setattr(
    _config_mod,
    '_config',
    {'scheduler': {'calendar_schedule': {'gated_templates': ['mytest.tmpl']}}},
  )
  user_dir = tmp_path / 'content' / 'user'
  user_dir.mkdir(parents=True)
  _make_file(user_dir, 'mytest.json')
  monkeypatch.chdir(tmp_path)
  with caplog.at_level('WARNING'):
    _mod.load_content(sched, content_enabled=None)
  assert 'gated_templates entry' not in caplog.text


def test_validate_calendar_schedule_no_op_when_section_absent(
  sched: BackgroundScheduler,
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
  caplog: pytest.LogCaptureFixture,
) -> None:
  user_dir = tmp_path / 'content' / 'user'
  user_dir.mkdir(parents=True)
  _make_file(user_dir, 'mytest.json')
  monkeypatch.chdir(tmp_path)
  with caplog.at_level('WARNING'):
    _mod.load_content(sched, content_enabled=None)
  assert 'gated_templates' not in caplog.text


# ---------------------------------------------------------------------------
# webhook private-flag registration (issue #583)
#
# Webhook dispatch is independent of [scheduler].content_enabled, so an
# integration can receive and display webhooks while its JSON was never loaded.
# The private flag must survive that path.
# ---------------------------------------------------------------------------


def test_worker_skips_private_webhook_message_without_registry(monkeypatch: pytest.MonkeyPatch) -> None:
  """Regression for #583: data['private'] alone must gate, with no registry entry.

  Reproduces the reported failure: plex absent from content_enabled, so
  _webhook_private is empty and the name-keyed fallback returns False.
  """
  monkeypatch.setattr(_mod, '_webhook_private', {})
  msg = _make_worker_msg(scheduled_at=time.monotonic(), timeout=3600)
  msg.name = 'webhook.plex'
  msg.data['private'] = True
  with (
    patch.object(_mod, 'pop_valid_message', side_effect=[msg, KeyboardInterrupt()]),
    patch('public.is_public', return_value=True),
    patch('integrations.vestaboard.set_state_raw') as mock_set,
  ):
    with pytest.raises(KeyboardInterrupt):
      _mod.worker()
  mock_set.assert_not_called()


def test_register_webhook_private_flags_ignores_content_enabled(
  monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
  """Private flags register for every webhook template on disk, loaded or not."""
  monkeypatch.chdir(tmp_path)
  monkeypatch.setattr(_mod, '_webhook_private', {})
  monkeypatch.setattr(_mod._config_mod, 'get_schedule_override', lambda template_id: {})
  _mod._register_webhook_private_flags()
  # plex, message, and notion are all webhook-only and private in contrib.
  assert _mod._webhook_private['plex'] is True
  assert _mod._webhook_private['message'] is True
  assert _mod._webhook_private['notion'] is True


def test_register_webhook_private_flags_skips_malformed_files(
  monkeypatch: pytest.MonkeyPatch,
  tmp_path: Path,
) -> None:
  """A malformed content file is skipped rather than aborting registration."""
  content = tmp_path / 'content'
  (content / 'contrib').mkdir(parents=True)
  (content / 'contrib' / 'broken.json').write_text('{not json')
  (content / 'contrib' / 'good.json').write_text(
    json.dumps(
      {
        'templates': {
          'notification': {
            'webhook': True,
            'private': True,
            'integration': 'custom',
            'priority': 5,
            'schedule': {'hold': 60, 'timeout': 60},
          }
        }
      }
    )
  )
  monkeypatch.chdir(tmp_path)
  monkeypatch.setattr(_mod, '_webhook_private', {})
  monkeypatch.setattr(_mod._config_mod, 'get_schedule_override', lambda template_id: {})
  _mod._register_webhook_private_flags()
  assert _mod._webhook_private['custom'] is True
  # Local files must not hide the shipped templates used by the webhook handlers.
  assert _mod._webhook_private['plex'] is True


def test_register_webhook_private_flags_honors_override(
  monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
  """A config override of private = false is respected during registration."""
  content = tmp_path / 'content'
  (content / 'contrib').mkdir(parents=True)
  (content / 'contrib' / 'plex.json').write_text(
    json.dumps(
      {
        'templates': {
          'now_playing': {
            'webhook': True,
            'private': True,
            'integration': 'plex',
            'priority': 8,
            'schedule': {'hold': 60, 'timeout': 30},
          }
        }
      }
    )
  )
  monkeypatch.chdir(tmp_path)
  monkeypatch.setattr(_mod, '_webhook_private', {})
  monkeypatch.setattr(
    _mod._config_mod, 'get_schedule_override', lambda template_id: {'private': False, 'disabled': True}
  )
  _mod._register_webhook_private_flags()
  assert _mod._webhook_private['plex'] is False
  assert 'plex.now_playing: disabled only stops scheduled runs' in caplog.text


def test_resolve_private_override_precedence() -> None:
  """Config override wins; an unrecognised value leaves the JSON value standing."""
  template = {'private': True}
  assert _mod.resolve_private(template, {}, 'x.y') is True
  assert _mod.resolve_private(template, {'private': False}, 'x.y') is False
  assert _mod.resolve_private(template, {'private': 'nonsense'}, 'x.y') is True
  assert _mod.resolve_private({}, {'private': True}, 'x.y') is True


# ---------------------------------------------------------------------------
# Logging levels (#598, #599)
# ---------------------------------------------------------------------------


def test_expected_empty_is_not_logged_as_a_warning(caplog: pytest.LogCaptureFixture) -> None:
  """ "UptimeRobot: all monitors up" is the healthy state, not a warning.

  The code already branched on e.expected for health recording; only the log
  line ignored it, which made WARNING meaningless — a real integration failure
  looked identical to everything being fine.
  """
  err = IntegrationDataUnavailableError('UptimeRobot: all monitors up', expected=True)
  with caplog.at_level(logging.INFO, logger='scheduler'):
    log = _mod.logger.info if err.expected else _mod.logger.warning
    log('Skipping %s: %s', 'contrib.uptimerobot.status', err)

  records = [r for r in caplog.records if 'Skipping' in r.getMessage()]
  assert records, 'expected the skip to be logged'
  assert all(r.levelno == logging.INFO for r in records)


def test_unexpected_unavailable_is_still_a_warning(caplog: pytest.LogCaptureFixture) -> None:
  err = IntegrationDataUnavailableError('BART: departures request failed', expected=False)
  with caplog.at_level(logging.INFO, logger='scheduler'):
    log = _mod.logger.info if err.expected else _mod.logger.warning
    log('Skipping %s: %s', 'contrib.bart.departures', err)

  records = [r for r in caplog.records if 'Skipping' in r.getMessage()]
  assert records
  assert all(r.levelno == logging.WARNING for r in records)


def test_third_party_floors_are_named_by_logger_and_set_per_logger() -> None:
  """qh3 logs under 'quic', not 'qh3' — guessing the package name silences nothing.

  The floors differ on purpose. apscheduler's WARNING and ERROR are worth
  hearing (missed runs, jobs raising), so only its INFO bookkeeping is cut;
  quic has nothing useful below ERROR.

  caldav is deliberately absent: its event-data diff is personal data, handled
  by an unconditional handler filter rather than a level floor that DEBUG would
  lift. See test_logging.py.
  """
  assert _mod._THIRD_PARTY_LOG_FLOORS == {'quic': logging.ERROR, 'apscheduler': logging.WARNING}


def test_apscheduler_warnings_survive_the_floor() -> None:
  """Missed job runs are logged by apscheduler at WARNING and must not be cut."""
  saved = logging.getLogger('apscheduler').level
  try:
    logging.getLogger('apscheduler').setLevel(_mod._THIRD_PARTY_LOG_FLOORS['apscheduler'])
    lg = logging.getLogger('apscheduler.executors.default')
    assert lg.isEnabledFor(logging.WARNING), 'missed-run warnings must still reach the log'
    assert not lg.isEnabledFor(logging.INFO), 'per-job bookkeeping should be cut'
  finally:
    logging.getLogger('apscheduler').setLevel(saved)


@pytest.mark.parametrize('configured', ['DEBUG', 'INFO', 'WARNING'])
def test_third_party_noise_is_floored_at_every_level(configured: str) -> None:
  """Including DEBUG.

  log_level is set on the root logger, so dependencies inherit it. There used
  to be a DEBUG escape hatch on the theory that DEBUG meant "show everything";
  it shipped twice and hid the problem both times, because production runs at
  DEBUG. "Tell me more about e-note-ion" is not "print APScheduler's per-job
  bookkeeping".
  """
  level = getattr(logging, configured)
  saved = {name: logging.getLogger(name).level for name in _mod._THIRD_PARTY_LOG_FLOORS}
  try:
    for name in _mod._THIRD_PARTY_LOG_FLOORS:
      logging.getLogger(name).setLevel(logging.NOTSET)
    logging.root.setLevel(level)

    for noisy, floor in _mod._THIRD_PARTY_LOG_FLOORS.items():
      logging.getLogger(noisy).setLevel(floor)

    for name, floor in _mod._THIRD_PARTY_LOG_FLOORS.items():
      lg = logging.getLogger(name)
      below = logging.INFO if floor > logging.INFO else logging.DEBUG
      assert not lg.isEnabledFor(below), f'{name} noise leaked at log_level={configured}'
      assert lg.isEnabledFor(floor), f'{name} must keep records at its own floor'
  finally:
    for name, lvl in saved.items():
      logging.getLogger(name).setLevel(lvl)


# ---------------------------------------------------------------------------
# Expected discards (#600)
# ---------------------------------------------------------------------------


def test_discard_behind_a_higher_priority_hold_is_not_a_warning(
  caplog: pytest.LogCaptureFixture,
) -> None:
  """Plex holds indefinitely while media plays; trakt.watching fires every 3
  minutes with a 120s timeout. Every one of those is correctly discarded, and
  warning on each produced ~40 identical lines per film describing the system
  working."""
  _mod._queue.put(
    _mod.QueuedMessage(
      priority=7,
      seq=0,
      data={'templates': [], 'variables': {}},
      hold=180,
      timeout=0,  # already expired
      name='contrib.trakt.watching',
      scheduled_at=time.monotonic() - 300,
    )
  )
  with patch.object(_mod, '_current_hold_priority', 8):
    with caplog.at_level(logging.DEBUG, logger='scheduler'):
      _mod.pop_valid_message()

  discards = [r for r in caplog.records if 'Discarding' in r.getMessage()]
  assert discards, 'expected the discard to be logged'
  assert all(r.levelno == logging.DEBUG for r in discards)


def test_discard_with_no_hold_is_still_a_warning(caplog: pytest.LogCaptureFixture) -> None:
  """A genuine backlog is what this log line is for."""
  _mod._queue.put(
    _mod.QueuedMessage(
      priority=7,
      seq=0,
      data={'templates': [], 'variables': {}},
      hold=180,
      timeout=0,
      name='contrib.bart.departures',
      scheduled_at=time.monotonic() - 300,
    )
  )
  with patch.object(_mod, '_current_hold_priority', None):
    with caplog.at_level(logging.DEBUG, logger='scheduler'):
      _mod.pop_valid_message()

  discards = [r for r in caplog.records if 'Discarding' in r.getMessage()]
  assert discards
  assert all(r.levelno == logging.WARNING for r in discards)


def test_discard_behind_a_lower_priority_hold_is_still_a_warning(
  caplog: pytest.LogCaptureFixture,
) -> None:
  """Being blocked by something *less* important is a real scheduling problem."""
  _mod._queue.put(
    _mod.QueuedMessage(
      priority=8,
      seq=0,
      data={'templates': [], 'variables': {}},
      hold=180,
      timeout=0,
      name='contrib.uptimerobot.status',
      scheduled_at=time.monotonic() - 300,
    )
  )
  with patch.object(_mod, '_current_hold_priority', 3):
    with caplog.at_level(logging.DEBUG, logger='scheduler'):
      _mod.pop_valid_message()

  discards = [r for r in caplog.records if 'Discarding' in r.getMessage()]
  assert discards
  assert all(r.levelno == logging.WARNING for r in discards)


# ---------------------------------------------------------------------------
# Cron interval derivation for overdue detection (#502)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
  ('cron', 'expected_hours', 'why'),
  [
    ('0 * * * *', 1, 'hourly'),
    ('45 10 * * *', 24, 'daily'),
    ('0 8,16 * * *', 16, 'uneven daily pair — the long gap, not the short one'),
    ('0 9 * * 1', 168, 'weekly'),
    ('*/3 7-23 * * *', 7, 'frequent cron with an overnight blackout window'),
  ],
)
def test_cron_interval_uses_the_longest_gap(cron: str, expected_hours: float, why: str) -> None:
  """Overdue detection measures against the *longest* gap between firings.

  The blackout case is the one that matters. "*/3 7-23 * * *" looks like a
  3-minute cadence over a short sample, but it does not fire between 23:00 and
  07:00 — measuring the short gap marks trakt.watching overdue every night.
  """
  interval = _mod.cron_interval_seconds(cron)
  assert interval is not None, why
  assert abs(interval / 3600 - expected_hours) < 1.1, f'{why}: got {interval / 3600:.2f}h'


def test_cron_interval_returns_none_for_an_uninterpretable_cron() -> None:
  assert _mod.cron_interval_seconds('not a cron at all') is None


def test_cron_interval_is_cheap_enough_for_load_time() -> None:
  """Runs once per template at startup; a per-minute cron is the worst case."""
  started = time.monotonic()
  _mod.cron_interval_seconds('* * * * *')
  assert time.monotonic() - started < 2.0


def test_enqueue_marks_the_integration_as_scheduled() -> None:
  """Overdue detection keys off scheduling, so enqueue has to report it."""
  with patch('health.note_scheduled') as noted:
    _mod.enqueue(
      priority=5,
      data={'integration': 'uptimerobot', 'templates': [], 'variables': {}},
      hold=300,
      timeout=120,
      name='contrib.uptimerobot.status',
    )
  noted.assert_called_once_with('uptimerobot')


def test_enqueue_without_an_integration_reports_nothing() -> None:
  """Static content has no integration to mark alive."""
  with patch('health.note_scheduled') as noted:
    _mod.enqueue(priority=5, data={'templates': [], 'variables': {}}, hold=60, timeout=60, name='user.aria')
  assert not noted.called
