# health.py
#
# Health tracking for the Vestaboard scheduler. Records outcomes for two
# kinds of targets:
#   1. Integrations — data sources (weather, bart, discogs, …) tracked via
#      success / expected_empty / error events.
#   2. The Vestaboard send path itself — tracked under the reserved target
#      name 'vestaboard' via success / error / locked events. This lets the
#      /health endpoint distinguish "fetch failed" from "display POST failed"
#      so a Vestaboard outage doesn't smear across every integration.
#
# Exposes a summary for the /health endpoint and periodic console log.
#
# Thread-safe: all state is behind a single lock.
#
# Events are persisted to data/health.jsonl so that health history survives
# container restarts. On startup, historical events are loaded from disk and
# entries older than _PURGE_DAYS are discarded. The data/ directory is
# declared as a Docker VOLUME so it persists automatically across container
# stop/start/recreate cycles without user configuration.

from __future__ import annotations

import json
import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_LOG_INTERVAL = 3600  # seconds between periodic health log entries

# How often overall status is re-evaluated for alerting. Much shorter than
# _LOG_INTERVAL: an hourly check would mean an outage goes unreported for up to
# an hour. Polling rather than reacting to events is required, not lazy — an
# integration going OVERDUE is defined by the *absence* of events, so nothing
# fires to react to.
_STATUS_WATCH_INTERVAL = 60

# A candidate status must persist this long before it is reported, so a single
# transient failure that resolves on the next run does not page anyone.
_DEFAULT_ALERT_CONFIRM_SECONDS = 120

# --- Persistence and threshold constants ---

# Runtime state directory. Declared as a Docker VOLUME (/app/data) so it
# persists across container lifecycle events without user-visible mounts.
# Other features that need persistent runtime state should also use this
# directory.
_LOG_DIR = Path('data')
_LOG_PATH = _LOG_DIR / 'health.jsonl'

_PURGE_DAYS = 7  # discard events older than this on startup and hourly
_PURGE_SECONDS = _PURGE_DAYS * 86400

# Status is HEALTHY when the non-error rate meets or exceeds this threshold.
_SUCCESS_RATE_THRESHOLD = 0.7

# This many good events in a row means the target works now, whatever came
# before. Waiting for old errors to leave the window kept an hourly integration
# red for 14 hours after it recovered.
_RECOVERY_STREAK = 3

# Number of recent events to keep per integration.
_WINDOW_SIZE = 20


class EventType(Enum):
  SUCCESS = 'success'
  EXPECTED_EMPTY = 'expected_empty'
  ERROR = 'error'
  LOCKED = 'locked'


class Status(Enum):
  HEALTHY = 'healthy'
  DEGRADED = 'degraded'
  OVERDUE = 'overdue'
  ERROR = 'error'
  UNKNOWN = 'unknown'


# An integration is overdue once this many expected firing intervals have
# passed with no event at all. Two rather than one so a single missed or
# slightly-late run is not an alert; the point is to catch a cron that has
# stopped, not one that ran late.
_OVERDUE_INTERVAL_MULTIPLIER = 2


@dataclass
class HealthEvent:
  timestamp: float
  event_type: EventType
  error_message: str | None = None


@dataclass
class _TargetState:
  registered_at: float
  events: deque[HealthEvent] = field(default_factory=lambda: deque(maxlen=_WINDOW_SIZE))
  # Seconds between expected firings, derived from the effective cron. None for
  # webhook-only targets, which fire on external events with no predictable
  # interval and are therefore never overdue.
  expected_interval: float | None = None
  # When this integration was last *scheduled*, which is not the same as when it
  # last produced an event — see note_scheduled().
  last_scheduled: float = 0.0
  # A stopped worker cannot recover by sending more events. This override
  # belongs to this process only, unlike its recorded failure.
  worker_stopped: bool = False
  # The service refused our key. Waiting for a second failure would only delay
  # the news, so this skips the single-failure allowance until something works.
  # Process-only too: preflight checks the key again at every start.
  credential_rejected: bool = False


# Reserved target name for the Vestaboard send path. Registered implicitly
# alongside the user's integrations so the /health endpoint can attribute
# display failures separately from integration data fetch failures.
VESTABOARD_TARGET = 'vestaboard'

_lock = threading.Lock()
_targets: dict[str, _TargetState] = {}
_started_at: float = 0.0
_log_timer: threading.Timer | None = None
_status_timer: threading.Timer | None = None

# Last status actually reported, and the candidate currently being confirmed.
_notified_status: Status | None = None
_pending_status: Status | None = None
_pending_since: float = 0.0


# ---------------------------------------------------------------------------
# Persistence helpers
# ---------------------------------------------------------------------------


def _load_log() -> None:
  """Load historical health events from disk, purging entries older than
  _PURGE_DAYS. Called once during init() before any integrations fire.

  Handles missing files (fresh install) and malformed lines (skipped with
  a warning). After loading, rewrites the file without purged entries.
  """
  try:
    lines = _LOG_PATH.read_text().splitlines()
  except FileNotFoundError:
    return
  except OSError as e:
    logger.warning('Health: could not read %s — %s', _LOG_PATH, e)
    return

  cutoff = time.time() - _PURGE_SECONDS
  kept_lines: list[str] = []

  for i, line in enumerate(lines):
    line = line.strip()
    if not line:
      continue
    try:
      obj = json.loads(line)
    except json.JSONDecodeError:
      logger.warning('Health: skipping malformed line %d in %s', i + 1, _LOG_PATH)
      continue

    ts = obj.get('ts')
    if not isinstance(ts, (int, float)) or ts < cutoff:
      continue

    name = obj.get('name', '')
    event_str = obj.get('event', '')
    try:
      event_type = EventType(event_str)
    except ValueError:
      logger.warning('Health: unknown event type %r on line %d', event_str, i + 1)
      continue

    error_msg = obj.get('error') if event_type == EventType.ERROR else None

    if name not in _targets:
      _targets[name] = _TargetState(registered_at=ts)
    _targets[name].events.append(HealthEvent(ts, event_type, error_msg))
    kept_lines.append(line)

  # Rewrite the file without purged entries.
  try:
    _LOG_DIR.mkdir(parents=True, exist_ok=True)
    _LOG_PATH.write_text('\n'.join(kept_lines) + '\n' if kept_lines else '')
  except OSError as e:
    logger.warning('Health: could not rewrite %s — %s', _LOG_PATH, e)


def _append_log(name: str, event_type: EventType, ts: float, error: str | None = None) -> None:
  """Append a single event to the health log file. Caller holds _lock."""
  entry: dict[str, Any] = {'ts': ts, 'name': name, 'event': event_type.value}
  if error is not None:
    entry['error'] = error
  try:
    _LOG_DIR.mkdir(parents=True, exist_ok=True)
    with open(_LOG_PATH, 'a') as f:
      f.write(json.dumps(entry, separators=(',', ':')) + '\n')
  except OSError as e:
    logger.warning('Health: could not write to %s — %s', _LOG_PATH, e)


def _purge_stale_events() -> bool:
  """Remove events older than _PURGE_DAYS from in-memory state.

  Returns True if any events were purged (caller should rewrite the log).
  Caller holds _lock.
  """
  cutoff = time.time() - _PURGE_SECONDS
  purged = False
  for state in _targets.values():
    before = len(state.events)
    state.events = deque(
      (e for e in state.events if e.timestamp >= cutoff),
      maxlen=_WINDOW_SIZE,
    )
    if len(state.events) < before:
      purged = True
  return purged


def _rewrite_log() -> None:
  """Rewrite the log file from current in-memory state. Caller holds _lock."""
  lines: list[str] = []
  for name, state in sorted(_targets.items()):
    for event in state.events:
      entry: dict[str, Any] = {
        'ts': event.timestamp,
        'name': name,
        'event': event.event_type.value,
      }
      if event.error_message is not None:
        entry['error'] = event.error_message
      lines.append(json.dumps(entry, separators=(',', ':')))
  try:
    _LOG_DIR.mkdir(parents=True, exist_ok=True)
    _LOG_PATH.write_text('\n'.join(lines) + '\n' if lines else '')
  except OSError as e:
    logger.warning('Health: could not rewrite %s — %s', _LOG_PATH, e)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def init() -> None:
  """Initialize the health system. Call once at scheduler startup.

  Loads persisted events from disk and registers the reserved Vestaboard
  send-path target so /health always reports it alongside integrations.
  """
  global _started_at
  _started_at = time.time()
  with _lock:
    _load_log()
    if VESTABOARD_TARGET not in _targets:
      _targets[VESTABOARD_TARGET] = _TargetState(registered_at=time.time())


def register(name: str) -> None:
  """Register a target for health tracking.

  Called at content load time for each integration template. Safe to call
  multiple times for the same name (e.g. when multiple templates use the
  same integration with different functions).
  """
  with _lock:
    if name not in _targets:
      _targets[name] = _TargetState(registered_at=time.time())


def set_expected_interval(name: str, seconds: float) -> None:
  """Record how often *name* is expected to fire, for overdue detection.

  Called once the effective cron is known, which is after config.toml schedule
  overrides have been applied — registering from the raw JSON cron would ignore
  a user who moved a job to a different cadence.

  Several templates can share one integration with different crons. The largest
  interval wins: flagging on the shortest would fire constantly for an
  integration that also has a daily template.
  """
  with _lock:
    state = _targets.get(name)
    if state is None:
      return
    if state.expected_interval is None or seconds > state.expected_interval:
      state.expected_interval = seconds


def note_scheduled(name: str) -> None:
  """Record that *name* was enqueued, whatever becomes of the message.

  Overdue detection asks "has this integration stopped firing". Health events
  cannot answer that on their own, because an event is only recorded once the
  worker pops the message and calls the integration — and a message that loses
  priority contention is discarded before that ever happens.

  A Plex now-playing card holds the board indefinitely, so during a film
  contrib.uptimerobot.status is enqueued every 5 minutes and discarded 2
  minutes later, never reaching the integration. Nothing is wrong: #600 already
  classifies exactly that discard as expected. Without this, overdue flagged it
  anyway and /health went red for the length of the film.

  Deliberately not a HealthEvent: this says the scheduler fired, not that the
  integration succeeded, and folding it into the event deque would corrupt the
  success-rate calculation.
  """
  with _lock:
    state = _targets.get(name)
    if state is not None:
      state.last_scheduled = time.time()


def _is_overdue(state: _TargetState, now: float) -> bool:
  """Return True if *state* has gone too long without firing. Caller holds _lock."""
  if state.expected_interval is None:
    return False
  # An integration cannot be overdue for a window in which the scheduler was
  # not running, so process start floors the reference. Without it, any outage
  # longer than 2x an interval makes every short-cadence integration report
  # overdue the moment we come back — /health returned 503 on startup after a
  # 50-minute stop until uptimerobot (5 min cadence) next fired.
  #
  # registered_at cannot serve as that floor: _load_log() rebuilds targets from
  # health.jsonl before register() runs, stamping them with the *event's*
  # timestamp, and register() leaves an existing target alone. So a restored
  # target carries an old registered_at too.
  last = state.events[-1].timestamp if state.events else state.registered_at
  # Being scheduled counts as alive even when the message never reached the
  # integration, so a long hold on the board cannot look like a stalled cron.
  reference = max(last, _started_at, state.last_scheduled)
  return (now - reference) > state.expected_interval * _OVERDUE_INTERVAL_MULTIPLIER


def record_success(name: str) -> None:
  """Record a successful call against the named target."""
  with _lock:
    state = _targets.get(name)
    if state is None:
      return
    ts = time.time()
    state.credential_rejected = False
    state.events.append(HealthEvent(ts, EventType.SUCCESS))
    _append_log(name, EventType.SUCCESS, ts)


def record_expected_empty(name: str) -> None:
  """Record an integration call that returned no data (expected)."""
  with _lock:
    state = _targets.get(name)
    if state is None:
      return
    ts = time.time()
    state.credential_rejected = False
    state.events.append(HealthEvent(ts, EventType.EXPECTED_EMPTY))
    _append_log(name, EventType.EXPECTED_EMPTY, ts)


def record_error(name: str, error: str, *, credential_rejected: bool = False) -> None:
  """Record a failed call against the named target.

  Pass credential_rejected when the service refused our key, so the target
  reports an error at once instead of after a second failure.
  """
  with _lock:
    state = _targets.get(name)
    if state is None:
      return
    ts = time.time()
    if credential_rejected:
      state.credential_rejected = True
    state.events.append(HealthEvent(ts, EventType.ERROR, error))
    _append_log(name, EventType.ERROR, ts, error)


def record_worker_stopped() -> None:
  """Report display delivery as unavailable regardless of past successes."""
  with _lock:
    state = _targets.get(VESTABOARD_TARGET)
    if state is None or state.worker_stopped:
      return
    state.worker_stopped = True
  record_error(VESTABOARD_TARGET, 'Display worker stopped. Restart the scheduler.')


def record_locked(name: str) -> None:
  """Record a Vestaboard 'locked' response (HTTP 423).

  423 is expected behavior during quiet hours or when the board is briefly
  rate-limited, so it is tracked separately from errors and does NOT count
  toward the success-rate denominator used to compute status.
  """
  with _lock:
    state = _targets.get(name)
    if state is None:
      return
    ts = time.time()
    state.events.append(HealthEvent(ts, EventType.LOCKED))
    _append_log(name, EventType.LOCKED, ts)


# Severity ordering for rolling up per-target statuses into one overall value.
# UNKNOWN ranks alongside HEALTHY so a freshly started process with nothing
# recorded yet reports 200 rather than alarming. Everything above HEALTHY drives
# /health to 503.
_STATUS_SEVERITY: dict[Status, int] = {
  Status.UNKNOWN: 0,
  Status.HEALTHY: 0,
  Status.DEGRADED: 1,
  # Not running at all is worse than running with some failures.
  Status.OVERDUE: 2,
  Status.ERROR: 3,
}


def _worst_status(current: Status, candidate: Status) -> Status:
  """Return whichever of the two is more severe.

  Single source of truth for the rollup — overall_status() and get_summary()
  both need it, and they previously carried separate copies that could (and
  did) drift apart.
  """
  return candidate if _STATUS_SEVERITY[candidate] > _STATUS_SEVERITY[current] else current


def _compute_status(state: _TargetState) -> Status:
  """Compute health status for a single target. Caller holds _lock.

  Uses a success-rate threshold instead of binary error detection. LOCKED
  events are excluded from the denominator so expected quiet-hours 423
  responses do not tank status. In order:
  - Display worker stopped, or credential rejected → error
  - Stopped firing → overdue
  - No scored events, or a single error and nothing else → unknown
  - At most one error → healthy
  - Last _RECOVERY_STREAK events all fine → healthy
  - All errors → error
  - Non-error rate ≥ _SUCCESS_RATE_THRESHOLD → healthy
  - Below threshold → degraded

  One error never counts on its own. A twice-daily integration has so few
  events that a single 503 put it at 50%, and /health stayed red for days.
  """
  # Overdue outranks the event-based statuses: an integration that stopped
  # firing hours ago is not "healthy" just because its last few recorded events
  # succeeded. This also covers the case the issue was scoped to (never fired
  # at all), since registered_at is the reference until the first event.
  if state.worker_stopped or state.credential_rejected:
    return Status.ERROR
  if _is_overdue(state, time.time()):
    return Status.OVERDUE

  scored = [e for e in state.events if e.event_type != EventType.LOCKED]
  if not scored:
    return Status.UNKNOWN
  errors = sum(1 for e in scored if e.event_type == EventType.ERROR)
  total = len(scored)
  if errors <= 1:
    return Status.UNKNOWN if errors == total else Status.HEALTHY
  if all(e.event_type != EventType.ERROR for e in scored[-_RECOVERY_STREAK:]):
    return Status.HEALTHY
  if errors == total:
    return Status.ERROR
  if (total - errors) / total >= _SUCCESS_RATE_THRESHOLD:
    return Status.HEALTHY
  return Status.DEGRADED


def _format_timestamp(ts: float | None) -> str | None:
  """Convert a Unix timestamp to ISO 8601 UTC string, or None."""
  if ts is None:
    return None
  return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def _target_detail(name: str, state: _TargetState) -> dict[str, Any]:
  """Build the per-target health detail dict. Caller holds _lock.

  `success_rate` and `total_events` exclude LOCKED events (they are not
  failures and would skew the denominator). `locked_events` reports the
  raw count of locked events in the window.
  """
  status = _compute_status(state)
  scored = [e for e in state.events if e.event_type != EventType.LOCKED]
  total = len(scored)
  errors = sum(1 for e in scored if e.event_type == EventType.ERROR)
  ok = total - errors
  locked = sum(1 for e in state.events if e.event_type == EventType.LOCKED)

  last_success: float | None = None
  last_expected_empty: float | None = None
  last_error: float | None = None
  last_error_message: str | None = None
  last_locked: float | None = None

  for event in reversed(state.events):
    if event.event_type == EventType.SUCCESS and last_success is None:
      last_success = event.timestamp
    elif event.event_type == EventType.EXPECTED_EMPTY and last_expected_empty is None:
      last_expected_empty = event.timestamp
    elif event.event_type == EventType.ERROR and last_error is None:
      last_error = event.timestamp
      last_error_message = event.error_message
    elif event.event_type == EventType.LOCKED and last_locked is None:
      last_locked = event.timestamp

  detail: dict[str, Any] = {
    'status': status.value,
    'last_success': _format_timestamp(last_success),
    'last_expected_empty': _format_timestamp(last_expected_empty),
    'last_error': _format_timestamp(last_error),
    'last_error_message': last_error_message,
    'last_locked': _format_timestamp(last_locked),
    'locked_events': locked,
    'success_rate': ok / total if total else None,
    'total_events': total,
    'registered_at': _format_timestamp(state.registered_at),
    # None for webhook-only targets, which have no predictable cadence.
    'expected_interval': state.expected_interval,
    'last_activity': _format_timestamp(state.events[-1].timestamp if state.events else state.registered_at),
  }
  return detail


def overall_status() -> Status:
  """Return the worst status across all registered integrations."""
  with _lock:
    worst = Status.HEALTHY
    for state in _targets.values():
      worst = _worst_status(worst, _compute_status(state))
    return worst


def get_summary() -> dict[str, Any]:
  """Return the full health summary for the /health endpoint.

  The Vestaboard send-path target is returned under its own top-level
  `vestaboard` key, separate from the `integrations` dict, so display
  failures can be attributed distinctly from integration fetch failures.
  """
  with _lock:
    integrations: dict[str, Any] = {}
    vestaboard_detail: dict[str, Any] | None = None
    worst = Status.HEALTHY
    for name, state in sorted(_targets.items()):
      detail = _target_detail(name, state)
      if name == VESTABOARD_TARGET:
        vestaboard_detail = detail
      else:
        integrations[name] = detail
      worst = _worst_status(worst, Status(detail['status']))

    return {
      'status': worst.value,
      'uptime_seconds': round(time.time() - _started_at) if _started_at else 0,
      'vestaboard': vestaboard_detail,
      'integrations': integrations,
    }


def _log_summary() -> None:
  """Log a one-line health summary plus details for non-healthy targets.

  Also purges stale events (older than _PURGE_DAYS) from memory and disk
  as a belt-and-suspenders check for long-running instances.
  """
  with _lock:
    # Periodic purge of stale events.
    if _purge_stale_events():
      _rewrite_log()

    if not _targets:
      return
    counts: dict[str, int] = {}
    problems: list[str] = []
    for name, state in sorted(_targets.items()):
      s = _compute_status(state)
      counts[s.value] = counts.get(s.value, 0) + 1
      if s in (Status.DEGRADED, Status.ERROR):
        scored = [e for e in state.events if e.event_type != EventType.LOCKED]
        total = len(scored)
        errors = sum(1 for e in scored if e.event_type == EventType.ERROR)
        ok = total - errors
        last_err = None
        for event in reversed(state.events):
          if event.event_type == EventType.ERROR:
            last_err = event.error_message
            break
        problems.append(f'  {s.value}: {name} ({ok}/{total} ok, last error: "{last_err}")')
      elif s == Status.OVERDUE:
        problems.append(f'  overdue: {name}')
      elif s == Status.UNKNOWN:
        age_min = round((time.time() - state.registered_at) / 60)
        failed = next((e for e in state.events if e.event_type == EventType.ERROR), None)
        reason = f'only run failed: "{failed.error_message}"' if failed else 'no events yet'
        problems.append(f'  unknown: {name} (registered {age_min}m ago, {reason})')

  total_count = sum(counts.values())
  parts = [f'{v} {k}' for k, v in counts.items()]
  logger.info('Health: %d targets — %s', total_count, ', '.join(parts))
  for line in problems:
    logger.info(line)


def start_periodic_log() -> None:
  """Start a repeating background timer that logs health summaries."""
  global _log_timer

  def _tick() -> None:
    global _log_timer
    try:
      _log_summary()
    except Exception:  # noqa: BLE001 — a summary failure must never kill the timer
      logger.exception('Health summary log failed')
    _log_timer = threading.Timer(_LOG_INTERVAL, _tick)
    _log_timer.daemon = True
    _log_timer.start()

  _log_timer = threading.Timer(_LOG_INTERVAL, _tick)
  _log_timer.daemon = True
  _log_timer.start()


def _alert_confirm_seconds() -> float:
  """Confirmation window before a status change is reported."""
  import config as _config_mod  # local import: health.py stays importable without a loaded config

  raw = _config_mod.get_optional('health', 'alert_confirm_seconds', str(_DEFAULT_ALERT_CONFIRM_SECONDS))
  try:
    value = float(raw)
  except ValueError:
    logger.warning('invalid [health] alert_confirm_seconds %r — using %s', raw, _DEFAULT_ALERT_CONFIRM_SECONDS)
    return _DEFAULT_ALERT_CONFIRM_SECONDS
  return max(0.0, value)


def check_status_transition(now: float | None = None) -> tuple[str, str] | None:
  """Evaluate overall status and report a sustained change.

  Returns the (previous, current) pair that was reported, or None. Separated
  from the timer so tests can drive it directly with an explicit clock.

  A change is only reported once the new status has held for the confirmation
  window. Without that, an integration that fails one run and recovers on the
  next would produce a healthy→error→healthy pair of notifications for a blip
  that never needed attention.
  """
  global _notified_status, _pending_status, _pending_since

  import healthalert as _alert_mod  # local import: keeps health.py importable standalone

  now = time.time() if now is None else now
  current = overall_status()

  with _lock:
    # A problem present at startup gets the same confirmation window as a
    # later one. Recovering before confirmation must not send a recovery.
    baseline = _notified_status or Status.HEALTHY
    if current == baseline:
      _pending_status = None
      return None

    if _pending_status != current:
      _pending_status = current
      _pending_since = now
      return None

    if (now - _pending_since) < _alert_confirm_seconds():
      return None

    _notified_status = current
    _pending_status = None

  logger.info('Health status changed: %s → %s', baseline.value, current.value)
  if _alert_mod.is_configured():
    _alert_mod.notify_status_change(baseline.value, current.value, get_summary())
  return baseline.value, current.value


def start_status_watch() -> None:
  """Start the repeating timer that watches for health status transitions."""
  global _status_timer

  def _tick() -> None:
    global _status_timer
    try:
      check_status_transition()
    except Exception:  # noqa: BLE001 — a watcher failure must never kill the timer
      logger.exception('Health status watch failed')
    _status_timer = threading.Timer(_STATUS_WATCH_INTERVAL, _tick)
    _status_timer.daemon = True
    _status_timer.start()

  _status_timer = threading.Timer(_STATUS_WATCH_INTERVAL, _tick)
  _status_timer.daemon = True
  _status_timer.start()


def stop_status_watch() -> None:
  """Cancel the status watch timer (for clean shutdown in tests)."""
  global _status_timer, _notified_status, _pending_status
  if _status_timer is not None:
    _status_timer.cancel()
    _status_timer = None
  _notified_status = None
  _pending_status = None


def stop_periodic_log() -> None:
  """Cancel the periodic log timer (for clean shutdown in tests)."""
  global _log_timer
  if _log_timer is not None:
    _log_timer.cancel()
    _log_timer = None


def reset() -> None:
  """Clear all state (for tests)."""
  global _started_at, _log_timer
  with _lock:
    _targets.clear()
    _started_at = 0.0
  stop_periodic_log()
  stop_status_watch()
