from typing import Any, Generator
from unittest.mock import MagicMock, patch

import pytest
import requests

import integrations.bart as bart
import integrations.vestaboard as vb
from exceptions import IntegrationDataUnavailableError


@pytest.fixture(autouse=True)
def reset_caches() -> Generator[None, None, None]:
  """Reset module-level caches before each test."""
  bart._dest_color_cache = None
  bart._departures_cache = None
  yield
  bart._dest_color_cache = None  # type: ignore[assignment]
  bart._departures_cache = None


@pytest.fixture()
def bart_config(monkeypatch: pytest.MonkeyPatch) -> None:
  """Patch config to provide BART settings without a real config file."""
  import config as _config_mod

  monkeypatch.setattr(
    _config_mod,
    '_config',
    {'bart': {'api_key': 'test-bart-key', 'station': 'MLPT', 'line1_dest': 'DALY'}},
  )


def _mock_routes_empty() -> MagicMock:
  """Routes API returning no routes (simplifies etd-only tests)."""
  mock = MagicMock()
  mock.raise_for_status.return_value = None
  mock.json.return_value = {'root': {'routes': {'route': []}}}
  return mock


def _mock_etd(dest: str = 'DALY', minutes: str = '5', color: str = 'GREEN') -> MagicMock:
  mock = MagicMock()
  mock.raise_for_status.return_value = None
  mock.json.return_value = {
    'root': {
      'station': [
        {
          'name': 'Milpitas',
          'etd': [{'abbreviation': dest, 'estimate': [{'minutes': minutes, 'color': color}]}],
        }
      ]
    }
  }
  return mock


# --- _format_minutes ---


def test_format_minutes_single_digit_zero_padded() -> None:
  assert bart._format_minutes('5') == '05'


def test_format_minutes_double_digit_unchanged() -> None:
  assert bart._format_minutes('12') == '12'


def test_format_minutes_leaving_returns_zero() -> None:
  assert bart._format_minutes('Leaving') == '00'


def test_format_minutes_zero_returns_zero() -> None:
  assert bart._format_minutes('0') == '00'


def test_format_minutes_non_numeric_passthrough() -> None:
  assert bart._format_minutes('unknown') == 'unknown'


# --- get_variables ---


def test_get_variables_returns_station_and_line1(bart_config: None) -> None:
  with patch('integrations.bart.fetch_with_retry', side_effect=[_mock_routes_empty(), _mock_etd()]):
    result = bart.get_variables()
  assert 'station' in result
  assert 'line1' in result
  assert result['station'][0][0] == 'Milpitas'


def test_get_variables_line1_fits_display(bart_config: None) -> None:
  with patch('integrations.bart.fetch_with_retry', side_effect=[_mock_routes_empty(), _mock_etd()]):
    result = bart.get_variables()
  line = result['line1'][0][0]
  assert vb.display_len(line) <= vb.model.cols


def test_get_variables_503_does_not_leak_key(bart_config: None) -> None:
  """Error on departures fetch must not include the API key in the error message."""
  err_resp = MagicMock()
  err_resp.status_code = 503
  err_resp.reason = 'Service Unavailable'

  with patch(
    'integrations.bart.fetch_with_retry',
    side_effect=[_mock_routes_empty(), requests.HTTPError(response=err_resp)],
  ):
    with pytest.raises(IntegrationDataUnavailableError) as exc_info:
      bart.get_variables()
  assert 'test-bart-key' not in str(exc_info.value)


# --- departures cache ---


def test_departures_cache_hit_within_ttl_returns_cached_value(bart_config: None) -> None:
  """On API failure within TTL, cached departures are returned instead of raising."""
  with patch('integrations.bart.fetch_with_retry', side_effect=[_mock_routes_empty(), _mock_etd(minutes='05')]):
    bart.get_variables()

  with patch('integrations.bart.fetch_with_retry', side_effect=[requests.ConnectionError()]):
    result = bart.get_variables()

  assert '05' in result['line1'][0][0]


def test_departures_cache_expired_raises_unavailable(bart_config: None, monkeypatch: pytest.MonkeyPatch) -> None:
  """On API failure with an expired cache, raises IntegrationDataUnavailableError."""
  import time

  with patch('integrations.bart.fetch_with_retry', side_effect=[_mock_routes_empty(), _mock_etd()]):
    bart.get_variables()

  assert bart._departures_cache is not None
  monkeypatch.setattr(bart._departures_cache, 'cached_at', time.monotonic() - bart._DEPARTURES_CACHE_TTL - 1)

  with patch('integrations.bart.fetch_with_retry', side_effect=[requests.ConnectionError()]):
    with pytest.raises(IntegrationDataUnavailableError):
      bart.get_variables()


def test_departures_cache_cold_start_raises_unavailable(bart_config: None) -> None:
  """With no cache and API down, raises IntegrationDataUnavailableError."""
  with patch(
    'integrations.bart.fetch_with_retry',
    side_effect=[_mock_routes_empty(), requests.ConnectionError()],
  ):
    with pytest.raises(IntegrationDataUnavailableError):
      bart.get_variables()


def test_departures_cache_updated_on_success(bart_config: None) -> None:
  """Successful fetch writes to the departures cache."""
  assert bart._departures_cache is None
  with patch('integrations.bart.fetch_with_retry', side_effect=[_mock_routes_empty(), _mock_etd()]):
    bart.get_variables()
  assert bart._departures_cache is not None


# Minimal ETD API response used across multiple tests.
_FAKE_ETD: dict[str, Any] = {
  'root': {
    'station': [
      {
        'name': 'Milpitas',
        'abbr': 'MLPT',
        'etd': [
          {
            'destination': 'Daly City',
            'abbreviation': 'DALY',
            'limited': '0',
            'estimate': [
              {
                'minutes': '5',
                'platform': '2',
                'direction': 'South',
                'length': '6',
                'color': 'GREEN',
                'hexcolor': '#339933',
                'bikeflag': '1',
                'delay': '0',
                'cancelflag': '0',
                'dynamicflag': '0',
              },
              {
                'minutes': '20',
                'platform': '2',
                'direction': 'South',
                'length': '6',
                'color': 'GREEN',
                'hexcolor': '#339933',
                'bikeflag': '1',
                'delay': '0',
                'cancelflag': '0',
                'dynamicflag': '0',
              },
            ],
          },
        ],
      }
    ]
  }
}

# Minimal routes and routeinfo API fixtures for cache tests.
_FAKE_ROUTES_ONE: dict[str, Any] = {'root': {'routes': {'route': [{'number': '6', 'color': 'GREEN'}]}}}

_FAKE_ROUTEINFO_6_DALY: dict[str, Any] = {
  'root': {
    'routes': {
      'route': {
        'number': '6',
        'destination': 'DALY',
        'config': {'station': ['MLPT', 'CIVC', 'DALY']},
      }
    }
  }
}

_FAKE_ROUTES_TWO: dict[str, Any] = {
  'root': {
    'routes': {
      'route': [
        {'number': '1', 'color': 'YELLOW'},
        {'number': '6', 'color': 'GREEN'},
      ]
    }
  }
}

_FAKE_ROUTEINFO_1_NO_MLPT: dict[str, Any] = {
  'root': {
    'routes': {
      'route': {
        'number': '1',
        'destination': 'ANTC',
        'config': {'station': ['SFIA', 'MLBR', 'ANTC']},
      }
    }
  }
}

_FAKE_ROUTES_MULTI_COLOR: dict[str, Any] = {
  'root': {
    'routes': {
      'route': [
        {'number': '4', 'color': 'ORANGE'},
        {'number': '6', 'color': 'GREEN'},
      ]
    }
  }
}

_FAKE_ROUTEINFO_4_BERY: dict[str, Any] = {
  'root': {
    'routes': {
      'route': {
        'number': '4',
        'destination': 'BERY',
        'config': {'station': ['MLPT', 'BERY']},
      }
    }
  }
}

_FAKE_ROUTEINFO_6_BERY: dict[str, Any] = {
  'root': {
    'routes': {
      'route': {
        'number': '6',
        'destination': 'BERY',
        'config': {'station': ['MLPT', 'BERY']},
      }
    }
  }
}


def _mock(json_data: dict[str, Any]) -> MagicMock:
  """Return a mock response with the given JSON payload."""
  m = MagicMock()
  m.json.return_value = json_data
  m.raise_for_status.return_value = None
  return m


# --- _build_line ---


def test_build_line_basic() -> None:
  estimates = [{'minutes': '5'}, {'minutes': '15'}]
  result = bart._build_line('[G]', estimates)
  assert result.startswith('[G]')
  assert '5' in result
  assert vb.display_len(result) <= vb.model.cols


def test_build_line_stops_at_col_limit() -> None:
  # Enough estimates to potentially overflow the board width
  estimates = [{'minutes': str(i)} for i in range(1, 30)]
  result = bart._build_line('[G]', estimates)
  assert vb.display_len(result) <= vb.model.cols


def test_build_line_empty_estimates() -> None:
  result = bart._build_line('[G]', [])
  assert result == '[G] --'


# --- _no_service_line ---


def test_no_service_line_known_dest() -> None:
  result = bart._no_service_line('DALY', {'DALY': ['[G]']})
  assert 'NO SERVICE' in result
  assert '[G]' in result


def test_no_service_line_unknown_dest() -> None:
  result = bart._no_service_line('ZZZZ', {})
  assert result == 'NO SERVICE'


def test_no_service_line_multi_color_uses_first() -> None:
  # When multiple tags exist, the first (lowest route number) is used.
  result = bart._no_service_line('BERY', {'BERY': ['[O]', '[G]']})
  assert result == '[O] NO SERVICE'


# --- _fetch_dest_colors ---


def test_fetch_dest_colors_maps_terminal_to_color() -> None:
  with patch(
    'integrations.bart.fetch_with_retry',
    side_effect=[_mock(_FAKE_ROUTES_ONE), _mock(_FAKE_ROUTEINFO_6_DALY)],
  ):
    result = bart._fetch_dest_colors('testkey', 'MLPT')
  assert result['DALY'] == ['[G]']


def test_fetch_dest_colors_excludes_routes_not_serving_origin() -> None:
  # Route 1 (YELLOW) has no MLPT — only route 6 (GREEN, DALY) should appear.
  with patch(
    'integrations.bart.fetch_with_retry',
    side_effect=[
      _mock(_FAKE_ROUTES_TWO),
      _mock(_FAKE_ROUTEINFO_1_NO_MLPT),
      _mock(_FAKE_ROUTEINFO_6_DALY),
    ],
  ):
    result = bart._fetch_dest_colors('testkey', 'MLPT')
  assert 'ANTC' not in result
  assert result.get('DALY') == ['[G]']


def test_fetch_dest_colors_handles_multiple_colors_per_dest() -> None:
  # Routes 4 (ORANGE) and 6 (GREEN) both serve BERY from MLPT.
  # Route 4 has a lower number so ORANGE appears first.
  with patch(
    'integrations.bart.fetch_with_retry',
    side_effect=[
      _mock(_FAKE_ROUTES_MULTI_COLOR),
      _mock(_FAKE_ROUTEINFO_4_BERY),
      _mock(_FAKE_ROUTEINFO_6_BERY),
    ],
  ):
    result = bart._fetch_dest_colors('testkey', 'MLPT')
  assert '[O]' in result['BERY']
  assert '[G]' in result['BERY']
  assert result['BERY'][0] == '[O]'


def test_fetch_dest_colors_raises_on_http_error() -> None:
  mock_fail = MagicMock()
  mock_fail.raise_for_status.side_effect = requests.HTTPError('network error')
  with patch('integrations.bart.fetch_with_retry', return_value=mock_fail):
    with pytest.raises(requests.HTTPError):
      bart._fetch_dest_colors('testkey', 'MLPT')


# --- get_variables ---


@pytest.fixture()
def bart_env(bart_config: None) -> None:
  # A warm color cache isolates the departures request from the routes API.
  bart._dest_color_cache = {}


def test_get_variables_happy_path(bart_env: None) -> None:
  mock_resp = MagicMock()
  mock_resp.json.return_value = _FAKE_ETD
  mock_resp.raise_for_status.return_value = None
  with patch('integrations.bart.fetch_with_retry', return_value=mock_resp):
    result = bart.get_variables()
  assert result['station'] == [['Milpitas']]
  assert len(result['line1']) == 1
  assert '[G]' in result['line1'][0][0]
  assert '5' in result['line1'][0][0]


def test_get_variables_no_service_when_dest_absent(bart_env: None) -> None:
  # ETD response has no entry for the requested destination
  empty_etd = {'root': {'station': [{'name': 'Milpitas', 'abbr': 'MLPT', 'etd': []}]}}
  mock_resp = MagicMock()
  mock_resp.json.return_value = empty_etd
  mock_resp.raise_for_status.return_value = None
  with patch('integrations.bart.fetch_with_retry', return_value=mock_resp):
    result = bart.get_variables()
  assert 'NO SERVICE' in result['line1'][0][0]


def test_get_variables_missing_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
  import config as _config_mod

  monkeypatch.setattr(_config_mod, '_config', {})
  with pytest.raises(ValueError, match='api_key'):
    bart.get_variables()


def test_get_variables_missing_station(monkeypatch: pytest.MonkeyPatch) -> None:
  import config as _config_mod

  monkeypatch.setattr(_config_mod, '_config', {'bart': {'api_key': 'testkey'}})
  with pytest.raises(ValueError, match='station'):
    bart.get_variables()


def test_get_variables_matches_by_abbreviation_code(bart_env: None) -> None:
  # BART_LINE_1_DEST="DALY" matches ETD entry with abbreviation="DALY"
  mock_resp = MagicMock()
  mock_resp.json.return_value = _FAKE_ETD
  mock_resp.raise_for_status.return_value = None
  with patch('integrations.bart.fetch_with_retry', return_value=mock_resp):
    result = bart.get_variables()
  assert '[G]' in result['line1'][0][0]
  assert '5' in result['line1'][0][0]


def test_get_variables_code_matching_is_case_insensitive(monkeypatch: pytest.MonkeyPatch) -> None:
  import config as _config_mod

  monkeypatch.setattr(_config_mod, '_config', {'bart': {'api_key': 'testkey', 'station': 'MLPT', 'line1_dest': 'daly'}})
  mock_resp = MagicMock()
  mock_resp.json.return_value = _FAKE_ETD
  mock_resp.raise_for_status.return_value = None
  with patch('integrations.bart.fetch_with_retry', return_value=mock_resp):
    result = bart.get_variables()
  assert '[G]' in result['line1'][0][0]


def test_get_variables_unknown_code_shows_no_service(monkeypatch: pytest.MonkeyPatch) -> None:
  import config as _config_mod

  monkeypatch.setattr(_config_mod, '_config', {'bart': {'api_key': 'testkey', 'station': 'MLPT', 'line1_dest': 'ZZZZ'}})
  mock_resp = MagicMock()
  mock_resp.json.return_value = _FAKE_ETD
  mock_resp.raise_for_status.return_value = None
  with patch('integrations.bart.fetch_with_retry', return_value=mock_resp):
    result = bart.get_variables()
  assert 'NO SERVICE' in result['line1'][0][0]


def test_get_variables_line2_absent_when_not_set(bart_env: None) -> None:
  mock_resp = MagicMock()
  mock_resp.json.return_value = _FAKE_ETD
  mock_resp.raise_for_status.return_value = None
  with patch('integrations.bart.fetch_with_retry', return_value=mock_resp):
    result = bart.get_variables()
  assert 'line2' not in result


_FAKE_ETD_TWO_DESTS: dict[str, Any] = {
  'root': {
    'station': [
      {
        'name': 'Milpitas',
        'abbr': 'MLPT',
        'etd': [
          {
            'destination': 'Daly City',
            'abbreviation': 'DALY',
            'limited': '0',
            'estimate': [
              {
                'minutes': '5',
                'platform': '2',
                'direction': 'South',
                'length': '6',
                'color': 'GREEN',
                'hexcolor': '#339933',
                'bikeflag': '1',
                'delay': '0',
                'cancelflag': '0',
                'dynamicflag': '0',
              },
            ],
          },
          {
            'destination': 'Berryessa/North San José',
            'abbreviation': 'BERY',
            'limited': '0',
            'estimate': [
              {
                'minutes': '10',
                'platform': '1',
                'direction': 'South',
                'length': '6',
                'color': 'GREEN',
                'hexcolor': '#339933',
                'bikeflag': '1',
                'delay': '0',
                'cancelflag': '0',
                'dynamicflag': '0',
              },
            ],
          },
        ],
      }
    ]
  }
}


def test_get_variables_two_lines(monkeypatch: pytest.MonkeyPatch) -> None:
  import config as _config_mod

  monkeypatch.setattr(
    _config_mod,
    '_config',
    {'bart': {'api_key': 'testkey', 'station': 'MLPT', 'line1_dest': 'DALY', 'line2_dest': 'BERY'}},
  )
  mock_resp = MagicMock()
  mock_resp.json.return_value = _FAKE_ETD_TWO_DESTS
  mock_resp.raise_for_status.return_value = None
  with patch('integrations.bart.fetch_with_retry', return_value=mock_resp):
    result = bart.get_variables()
  assert 'line1' in result
  assert 'line2' in result
  assert '5' in result['line1'][0][0]
  assert '10' in result['line2'][0][0]


def test_get_variables_http_error_does_not_leak_key(monkeypatch: pytest.MonkeyPatch) -> None:
  import config as _config_mod

  api_key = 'supersecretkey99'
  monkeypatch.setattr(_config_mod, '_config', {'bart': {'api_key': api_key, 'station': 'MLPT', 'line1_dest': 'DALY'}})
  mock_resp = MagicMock()
  mock_resp.status_code = 401
  mock_resp.reason = 'Unauthorized'
  mock_resp.raise_for_status.side_effect = requests.HTTPError(response=mock_resp)
  with patch('integrations.bart.fetch_with_retry', return_value=mock_resp):
    with pytest.raises(IntegrationDataUnavailableError) as exc_info:
      bart.get_variables()
  assert api_key not in str(exc_info.value)


# --- get_variables — color cache ---


def test_get_variables_populates_color_cache(bart_env: None) -> None:
  bart._dest_color_cache = None
  with patch(
    'integrations.bart.fetch_with_retry',
    side_effect=[
      _mock(_FAKE_ROUTES_ONE),  # routes call
      _mock(_FAKE_ROUTEINFO_6_DALY),  # routeinfo route 6
      _mock(_FAKE_ETD),  # ETD call
    ],
  ):
    bart.get_variables()
  assert bart._dest_color_cache is not None
  assert '[G]' in (bart._dest_color_cache or {}).get('DALY', [])


def test_get_variables_routes_api_failure_does_not_crash(bart_env: None, caplog: pytest.LogCaptureFixture) -> None:
  # Routes API fails — get_variables should still return ETD data and degrade
  # no-service lines to colorless 'NO SERVICE'.
  bart._dest_color_cache = None
  empty_etd = {'root': {'station': [{'name': 'Milpitas', 'abbr': 'MLPT', 'etd': []}]}}
  mock_fail = MagicMock()
  mock_fail.raise_for_status.side_effect = requests.HTTPError('network error')
  with patch(
    'integrations.bart.fetch_with_retry',
    side_effect=[mock_fail, _mock(empty_etd)],
  ):
    result = bart.get_variables()
  assert result['line1'][0][0] == 'NO SERVICE'
  assert 'WARNING' in caplog.text


def test_get_variables_uses_cached_colors_on_second_call(bart_env: None) -> None:
  # Cache is already populated (autouse sets it to {}). The routes API must
  # NOT be called — only the single ETD request should happen.
  bart._dest_color_cache = {'DALY': ['[G]']}
  with patch('integrations.bart.fetch_with_retry', return_value=_mock(_FAKE_ETD)) as mock_get:
    bart.get_variables()
  # Only one requests.get call (the ETD); no routes/routeinfo calls.
  assert mock_get.call_count == 1


def test_cancelled_trains_do_not_set_color_or_departure_time(bart_config: None) -> None:
  etd = _mock_etd()
  estimates = etd.json.return_value['root']['station'][0]['etd'][0]['estimate']
  estimates.insert(0, {'color': 'RED', 'cancelflag': '1'})
  with patch.object(bart, 'fetch_with_retry', side_effect=[_mock_routes_empty(), etd]):
    assert bart.get_variables()['line1'] == [['[G] 05']]


def test_all_departures_cancelled_means_no_service(bart_config: None) -> None:
  etd = _mock_etd()
  etd.json.return_value['root']['station'][0]['etd'][0]['estimate'][0]['cancelflag'] = 1
  with patch.object(bart, 'fetch_with_retry', side_effect=[_mock_routes_empty(), etd]):
    assert bart.get_variables()['line1'] == [['NO SERVICE']]
