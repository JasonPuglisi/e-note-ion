"""Failure handling shared by Google and Trakt device logins."""

import logging
import threading
import time
from collections.abc import Callable, Mapping

import requests

from exceptions import IntegrationDataUnavailableError

logger = logging.getLogger(__name__)


def store(section: str, values: Mapping[str, str | int]) -> None:
  """Retain rotated credentials in memory even if config.toml is unwritable."""
  import config as _config_mod

  try:
    _config_mod.write_config_section(section, values)
  except OSError, ValueError:
    # Reusing the previous refresh token could invalidate the new one.
    _config_mod.cache_section(section, values)
    logger.error('Could not save [%s] to config.toml. Login changes are in memory only.', section)


def _invalid_grant(response: requests.Response | None) -> bool:
  if response is None or response.status_code not in (400, 401):
    return False
  try:
    body = response.json()
  except ValueError:
    return False
  return isinstance(body, dict) and body.get('error') == 'invalid_grant'


def refresh(
  provider: str,
  exchange: Callable[[], None],
  clear: Callable[[], None],
  sign_in: Callable[[], None],
) -> None:
  """A transient failure must never discard a stored login."""
  try:
    exchange()
  except requests.RequestException as exc:
    if _invalid_grant(exc.response):
      logger.warning('%s rejected the refresh grant. Starting sign-in again.', provider)
      clear()
      sign_in()
      raise IntegrationDataUnavailableError(f'{provider} auth pending — re-authentication required') from None
    # An OAuth error body or a transport exception can contain sensitive data.
    reason = f'HTTP {exc.response.status_code}' if exc.response is not None else type(exc).__name__
    raise IntegrationDataUnavailableError(f'{provider} refresh failed ({reason}). Will retry later.') from None


class DeviceFlow:
  """Allow one sign-in attempt per provider and pause between attempts."""

  def __init__(self, name: str) -> None:
    self.name = name
    self._lock = threading.Lock()
    self._running = False
    self._retry_at = 0.0

  def start(self, attempt: Callable[[], None]) -> None:
    with self._lock:
      if self._running or time.monotonic() < self._retry_at:
        return
      self._running = True

    def run() -> None:
      try:
        attempt()
      finally:
        with self._lock:
          self._running = False
          self._retry_at = time.monotonic() + 60

    try:
      threading.Thread(target=run, daemon=True, name=self.name).start()
    except RuntimeError:
      with self._lock:
        self._running = False
      raise
