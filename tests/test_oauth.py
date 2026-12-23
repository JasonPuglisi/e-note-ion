"""Shared recovery contract for Google and Trakt, with no live credentials."""

import time
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
import requests

import config as _config_mod
from exceptions import IntegrationDataUnavailableError
from integrations import google, oauth, trakt


@pytest.fixture(params=['google', 'trakt'])
def provider(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
  name = request.param
  module = google if name == 'google' else trakt
  monkeypatch.setattr(module, '_device_flow', oauth.DeviceFlow(name))
  monkeypatch.setattr(_config_mod, '_CONFIG_PATH', tmp_path / 'config.toml')
  monkeypatch.setattr(
    _config_mod,
    '_config',
    {
      name: {
        'client_id': 'dummy',
        'client_secret': 'dummy',
        'auth': {'access_token': 'original', 'refresh_token': 'old', 'expires_at': int(time.time()) - 1},
      }
    },
  )
  return module, name + '.auth'


def _get(module) -> str:
  return google.get_token('scope') if module is google else trakt._get_token()


@pytest.mark.parametrize('status', [429, 503, 400, 401])
def test_refresh_failure_keeps_login_for_later(provider, status: int) -> None:
  module, section = provider
  response = Mock(status_code=status)
  response.raise_for_status.side_effect = requests.HTTPError(response=response)
  # A rate limit or server error never establishes a definite rejection.
  response.json.return_value = {'error': 'invalid_grant' if status in (429, 503) else 'invalid_client'}
  with patch('requests.post', return_value=response), patch.object(module, '_ensure_authenticated') as sign_in:
    if module is google:
      google.preflight('scope')
    else:
      trakt.preflight()
    with pytest.raises(IntegrationDataUnavailableError, match=f'HTTP {status}'):
      _get(module)
    sign_in.assert_not_called()
  assert _config_mod.get(section, 'access_token') == 'original'
  assert _config_mod.get(section, 'refresh_token') == 'old'


def test_invalid_grant_requires_new_sign_in(provider) -> None:
  module, section = provider
  response = Mock(status_code=400)
  response.raise_for_status.side_effect = requests.HTTPError(response=response)
  response.json.return_value = {'error': 'invalid_grant'}
  with patch('requests.post', return_value=response), patch.object(module, '_ensure_authenticated') as sign_in:
    with pytest.raises(IntegrationDataUnavailableError, match='re-authentication'):
      _get(module)
    sign_in.assert_called_once()
  assert not _config_mod.get_optional(section, 'refresh_token')


@pytest.mark.parametrize('save_error', [PermissionError, ValueError])
def test_new_tokens_survive_failed_write(provider, caplog: pytest.LogCaptureFixture, save_error) -> None:
  module, section = provider
  response = Mock(status_code=200)
  response.json.return_value = {'access_token': 'new-access', 'refresh_token': 'rotated', 'expires_in': 604800}
  with (
    patch('requests.post', return_value=response) as post,
    patch.object(_config_mod, 'write_config_section', side_effect=save_error('sensitive details')),
  ):
    assert _get(module) == 'new-access'
    assert _get(module) == 'new-access'
    post.assert_called_once()
  assert _config_mod.get(section, 'refresh_token') == 'rotated'
  assert 'in memory only' in caplog.text
  assert 'sensitive details' not in caplog.text
  assert 'rotated' not in caplog.text


def test_device_sign_in_can_retry_after_cooldown(provider) -> None:
  module, _ = provider
  args = ('scope',) if module is google else ()
  with (
    patch('threading.Thread') as thread,
    patch('time.monotonic', return_value=10) as clock,
    patch('requests.post', side_effect=requests.Timeout),
  ):
    module._ensure_authenticated(*args)
    module._ensure_authenticated(*args)
    thread.assert_called_once()
    thread.call_args.kwargs['target']()
    module._ensure_authenticated(*args)
    thread.assert_called_once()
    clock.return_value += 61
    module._ensure_authenticated(*args)
    assert thread.call_count == 2
