"""Check Trakt's public media objects with only TRAKT_CLIENT_ID.

The all-shows calendar has the same show and episode objects as the private
calendar. The user-specific wrappers and OAuth flow stay in test_trakt.py.
"""

import os
from datetime import datetime

import pytest

import integrations.trakt as trakt
from integrations.http import fetch_with_retry

pytestmark = [
  pytest.mark.integration,
  pytest.mark.require_env('TRAKT_CLIENT_ID'),
  pytest.mark.usefixtures('require_env'),
]


def test_calendar_live() -> None:
  # One past day keeps the response small and avoids depending on upcoming shows.
  response = fetch_with_retry(
    'GET',
    f'{trakt._TRAKT_API_BASE}/calendars/all/shows/2025-01-15/1',
    headers=trakt._app_headers(os.environ['TRAKT_CLIENT_ID']),
    timeout=10,
  )
  response.raise_for_status()
  entries = response.json()
  assert isinstance(entries, list) and entries
  for entry in entries:
    assert datetime.fromisoformat(entry['first_aired']).tzinfo is not None
    assert isinstance(entry['show']['title'], str)
    assert isinstance(entry['show']['ids']['trakt'], int)
    episode = entry['episode']
    assert isinstance(episode['number'], int)
    assert isinstance(episode['season'], int)
    assert isinstance(episode.get('title'), str | None)
    assert isinstance(episode['ids'], dict)


def test_movie_live() -> None:
  response = fetch_with_retry(
    'GET',
    f'{trakt._TRAKT_API_BASE}/movies/1',
    headers=trakt._app_headers(os.environ['TRAKT_CLIENT_ID']),
    timeout=10,
  )
  response.raise_for_status()
  movie = response.json()
  assert isinstance(movie['title'], str) and movie['title']
  assert isinstance(movie['ids']['tmdb'], int)
