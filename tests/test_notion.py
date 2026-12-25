from typing import Any, Generator
from unittest.mock import patch

import pytest

import integrations.notion as notion
import integrations.vestaboard as _vb
from scheduler import WebhookMessage


def _make_payload(
  message: str = 'task completed',
  urgent: bool = False,
  tag_select: dict[str, Any] | None = None,
  tag_missing: bool = False,
) -> dict[str, Any]:
  """Return a minimal Notion automation webhook payload."""
  properties: dict[str, Any] = {
    'message': {
      'type': 'title',
      'title': [{'type': 'text', 'plain_text': message}],
    },
    'urgent': {'type': 'checkbox', 'checkbox': urgent},
  }
  if not tag_missing:
    properties['tag'] = {'type': 'select', 'select': tag_select}
  return {
    'source': {'type': 'automation'},
    'data': {'object': 'page', 'properties': properties},
  }


@pytest.fixture(autouse=True)
def _mock_config() -> Generator[None, None, None]:
  with patch('config.get_schedule_override', return_value={}):
    yield


# --- Message handling ---


def test_valid_message_returns_webhook_message() -> None:
  result = notion.handle_webhook(_make_payload('task completed'))
  assert isinstance(result, WebhookMessage)
  assert result.data['variables'] == {'header': [['[W] NOTION']], 'message': [['TASK COMPLETED']]}


def test_message_uppercased() -> None:
  result = notion.handle_webhook(_make_payload('hello world'))
  assert isinstance(result, WebhookMessage)
  assert result.data['variables']['message'] == [['HELLO WORLD']]


def test_multiline_message_splits_on_newlines() -> None:
  result = notion.handle_webhook(_make_payload('line one\nline two\nline three'))
  assert isinstance(result, WebhookMessage)
  assert result.data['variables']['message'] == [['LINE ONE', 'LINE TWO', 'LINE THREE']]


@pytest.mark.parametrize(
  'message,expected',
  [
    ('Task completed: Q1 planning', ['TASK COMPLETED:', 'Q1 PLANNING']),
    ('Deploy done\nAll green', ['DEPLOY DONE', 'ALL GREEN']),
    ('Task completed: Q1 planning\nBy the team', ['TASK COMPLETED:', 'Q1 PLANNING...']),
  ],
)
def test_long_lines_wrap_on_a_note(monkeypatch: pytest.MonkeyPatch, message: str, expected: list[str]) -> None:
  monkeypatch.setattr(_vb, 'model', _vb.VestaboardModel.NOTE)
  result = notion.handle_webhook(_make_payload(message))
  assert isinstance(result, WebhookMessage)
  grid = _vb.render(result.data['templates'], result.data['variables'], result.data['truncation'])
  assert [row.rstrip() for row in _vb.render_grid_text(grid).splitlines()] == ['W NOTION', *expected]


def test_empty_message_returns_none() -> None:
  payload = _make_payload()
  payload['data']['properties']['message']['title'] = [{'plain_text': ''}]
  assert notion.handle_webhook(payload) is None


def test_blank_only_message_returns_none() -> None:
  assert notion.handle_webhook(_make_payload('   \n  ')) is None


def test_missing_message_returns_none() -> None:
  payload = _make_payload()
  payload['data']['properties']['message']['title'] = []
  assert notion.handle_webhook(payload) is None


def test_missing_data_key_returns_none() -> None:
  assert notion.handle_webhook({'source': {'type': 'automation'}}) is None


def test_missing_properties_key_returns_none() -> None:
  assert notion.handle_webhook({'data': {'object': 'page'}}) is None


# --- urgent field ---


def test_urgent_false_by_default() -> None:
  result = notion.handle_webhook(_make_payload(urgent=False))
  assert isinstance(result, WebhookMessage)
  assert result.interrupt is False


def test_urgent_true_sets_interrupt() -> None:
  result = notion.handle_webhook(_make_payload(urgent=True))
  assert isinstance(result, WebhookMessage)
  assert result.interrupt is True


def test_urgent_false_explicit() -> None:
  result = notion.handle_webhook(_make_payload(urgent=False))
  assert isinstance(result, WebhookMessage)
  assert result.interrupt is False


# --- tag / supersede_tag ---


def test_default_tag_is_notion() -> None:
  result = notion.handle_webhook(_make_payload(tag_select=None))
  assert isinstance(result, WebhookMessage)
  assert result.supersede_tag == 'notion'


def test_tag_missing_from_properties_uses_default() -> None:
  result = notion.handle_webhook(_make_payload(tag_missing=True))
  assert isinstance(result, WebhookMessage)
  assert result.supersede_tag == 'notion'


def test_custom_tag_is_namespaced() -> None:
  result = notion.handle_webhook(_make_payload(tag_select={'name': 'reminders'}))
  assert isinstance(result, WebhookMessage)
  assert result.supersede_tag == 'notion.reminders'


def test_empty_tag_disables_superseding() -> None:
  result = notion.handle_webhook(_make_payload(tag_select={'name': ''}))
  assert isinstance(result, WebhookMessage)
  assert result.supersede_tag == ''


# --- Config defaults ---


def test_default_priority_and_hold() -> None:
  result = notion.handle_webhook(_make_payload())
  assert isinstance(result, WebhookMessage)
  assert result.priority == 7
  assert result.hold == 120
  assert result.timeout == 120


def test_config_override_applied() -> None:
  with patch('config.get_schedule_override', return_value={'hold': 60, 'priority': 9}):
    result = notion.handle_webhook(_make_payload())
  assert isinstance(result, WebhookMessage)
  assert result.hold == 60
  assert result.priority == 9


# --- header and color ---


def _header_row(monkeypatch: pytest.MonkeyPatch, properties: dict[str, Any]) -> str:
  """Render a message with extra properties on a Note and return its first row."""
  monkeypatch.setattr(_vb, 'model', _vb.VestaboardModel.NOTE)
  payload = _make_payload('all good')
  payload['data']['properties'].update(properties)
  result = notion.handle_webhook(payload)
  assert isinstance(result, WebhookMessage)
  grid = _vb.render(result.data['templates'], result.data['variables'], result.data['truncation'])
  rows = [row.rstrip() for row in _vb.render_grid_text(grid).splitlines()]
  assert rows[1:] == ['ALL GOOD', '']  # the header never takes a second row
  return rows[0]


def _text(*parts: Any) -> dict[str, Any]:
  return {'type': 'rich_text', 'rich_text': [{'type': 'text', 'plain_text': part} for part in parts]}


def _select(name: Any) -> dict[str, Any]:
  return {'type': 'select', 'select': {'name': name}}


@pytest.mark.parametrize(
  'properties,expected',
  [
    ({}, 'W NOTION'),
    ({'header': _text('Alert'), 'color': _select('red')}, 'R ALERT'),
    ({'header': _text('Deploy')}, 'W DEPLOY'),
    ({'color': _select('green')}, 'G NOTION'),
    ({'color': _select(' Violet ')}, 'V NOTION'),
    ({'header': _text('Dep', 'loy')}, 'W DEPLOY'),
    # Nothing to show
    ({'header': _text()}, 'W NOTION'),
    ({'header': _text('  \n ')}, 'W NOTION'),
    ({'header': _text('日本語')}, 'W NOTION'),
    ({'color': {'type': 'select', 'select': None}}, 'W NOTION'),
    ({'color': _select('black')}, 'W NOTION'),
    ({'color': _select('[R]')}, 'W NOTION'),
    # Has to stay on one row, with one square
    ({'header': _text('Two\nlines')}, 'W TWO LINES'),
    ({'header': _text('Thirteen char')}, 'W THIRTEEN CHAR'),
    ({'header': _text('Production deploy')}, 'W PRODUCTION...'),
    ({'header': _text('x' * 60_000)}, 'W XXXXXXXXXX...'),
    ({'header': _text('[R] alert')}, 'W R ALERT'),
    ({'header': _text('[[R]] alert')}, 'W R ALERT'),
    ({'header': _text('{message}')}, 'W MESSAGE'),
  ],
)
def test_header_row(monkeypatch: pytest.MonkeyPatch, properties: dict[str, Any], expected: str) -> None:
  assert _header_row(monkeypatch, properties) == expected


@pytest.mark.parametrize(
  'bad', [None, 'red', 5, [], {}, {'rich_text': 'x', 'select': 'x'}, {'rich_text': [None, 'x', {}]}]
)
def test_malformed_header_and_color_use_the_default(monkeypatch: pytest.MonkeyPatch, bad: Any) -> None:
  assert _header_row(monkeypatch, {'header': bad, 'color': bad}) == 'W NOTION'


@pytest.mark.parametrize('name', [5, ['red'], {'a': 1}, None])
def test_malformed_color_name_uses_the_default(monkeypatch: pytest.MonkeyPatch, name: Any) -> None:
  assert _header_row(monkeypatch, {'color': _select(name)}) == 'W NOTION'


# --- Color tag handling ---


def test_color_tag_replaced_with_letter() -> None:
  # [R] → R (brackets not in VB charset; keep the letter)
  result = notion.handle_webhook(_make_payload('[R] alert'))
  assert isinstance(result, WebhookMessage)
  assert result.data['variables']['message'] == [['R ALERT']]


def test_all_color_tags_replaced() -> None:
  result = notion.handle_webhook(_make_payload('[R][O][Y][G][B][V][W][K]'))
  assert isinstance(result, WebhookMessage)
  assert result.data['variables']['message'] == [['ROYGBVWK']]


def test_inline_color_tag_replaced() -> None:
  result = notion.handle_webhook(_make_payload('[G]reen light'))
  assert isinstance(result, WebhookMessage)
  assert result.data['variables']['message'] == [['GREEN LIGHT']]


# --- credential_name ---


def test_credential_name_none_accepted() -> None:
  result = notion.handle_webhook(_make_payload(), credential_name=None)
  assert isinstance(result, WebhookMessage)


def test_credential_name_passed() -> None:
  result = notion.handle_webhook(_make_payload(), credential_name='notion')
  assert isinstance(result, WebhookMessage)


# --- Error handling ---


def test_exception_returns_none(caplog: pytest.LogCaptureFixture) -> None:
  with patch.object(notion, '_load_template_config', side_effect=RuntimeError('boom')):
    result = notion.handle_webhook(_make_payload())
  assert result is None
  assert 'Notion webhook error' in caplog.text


# ---------------------------------------------------------------------------
# private flag (issue #583)
# ---------------------------------------------------------------------------


def test_notion_data_marked_private() -> None:
  """notion.json marks notification private; the flag must travel on the message.

  scheduler._webhook_private is only populated for content files that were
  actually loaded, so a notion.json absent from [scheduler].content_enabled
  would otherwise reach the board while public mode is active.
  """
  result = notion.handle_webhook(_make_payload('task completed'))
  assert isinstance(result, WebhookMessage)
  assert result.data['private'] is True


def test_notion_private_override_false_omits_flag() -> None:
  """[notion.schedules.notification] private = false wins over the JSON default."""
  with patch('config.get_schedule_override', return_value={'private': False}):
    result = notion.handle_webhook(_make_payload('task completed'))
  assert isinstance(result, WebhookMessage)
  assert 'private' not in result.data
