"""Check Trakt's public media objects with only TRAKT_CLIENT_ID.

The all-shows calendar has the same show and episode objects as the private
calendar. The user-specific wrappers and OAuth flow stay in test_trakt.py.
"""

import os
from datetime import datetime

import pytest

import integrations.trakt as trakt
from integrations.http import fetch_with_retry, user_agent

pytestmark = [
  pytest.mark.integration,
  pytest.mark.require_env('TRAKT_CLIENT_ID'),
  pytest.mark.usefixtures('require_env'),
]


@pytest.fixture
def public_headers() -> dict[str, str]:
  return {
    'Content-Type': 'application/json',
    'trakt-api-version': '2',
    'trakt-api-key': os.environ['TRAKT_CLIENT_ID'],
    'User-Agent': user_agent(),
  }


def test_calendar_live(public_headers: dict[str, str]) -> None:
  # One past day keeps the response small and avoids depending on upcoming shows.
  response = fetch_with_retry(
    'GET',
    f'{trakt._TRAKT_API_BASE}/calendars/all/shows/2025-01-15/1',
    headers=public_headers,
    timeout=10,
  )
  response.raise_for_status()
  entries = response.json()
  assert isinstance(entries, list) and entries
  for entry in entries:
    assert datetime.fromisoformat(entry['first_aired']).tzinfo is not None
    assert isinstance(entry['show']['title'], str)
    assert isinstance(entry['show']['ids']['trakt'], int)
    assert isinstance(entry['show']['ids'].get('tmdb'), int | None)
    episode = entry['episode']
    assert isinstance(episode['number'], int)
    assert isinstance(episode.get('season'), int | None)
    assert isinstance(episode.get('title'), str | None)
    assert isinstance(episode['ids'].get('tvdb'), int | None)
    assert isinstance(episode['ids'].get('imdb'), str | None)


def test_movie_live(public_headers: dict[str, str]) -> None:
  response = fetch_with_retry(
    'GET',
    f'{trakt._TRAKT_API_BASE}/movies/1',
    headers=public_headers,
    timeout=10,
  )
  response.raise_for_status()
  movie = response.json()
  assert isinstance(movie['title'], str) and movie['title']
  assert isinstance(movie['ids']['tmdb'], int)
