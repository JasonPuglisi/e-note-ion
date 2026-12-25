# config.py
#
# TOML configuration loader.
#
# Call load_config() once at startup (e.g. from main()). All other functions
# read from the module-level cache and may be called from any thread.
#
# Integration modules import config inside their functions so they can be
# imported in tests without a real config file present.

import errno
import logging
import os
import re
import sys
import tempfile
import threading
import tomllib
from collections.abc import Mapping
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_CONFIG_PATH = Path('config.toml')

# Serialises the read-modify-write cycle in write_section_values,
# write_config_section, and delete_config_section. Without it, the webhook
# thread (public/quiet toggles, message registration, diving) and APScheduler
# job threads (Trakt and Google token refresh) can interleave and silently drop
# one another's updates. RLock rather than Lock because migration helpers call
# the writers in a loop and may later want the lock themselves.
_write_lock = threading.RLock()

# errnos that mean "this filesystem will not let you rename over the target".
# The important one is EBUSY: config.toml is bind-mounted as a *single file* in
# the documented Docker deployment, which pins the inode and makes os.replace
# fail. Falling back to an in-place write keeps those installs working.
_REPLACE_UNSUPPORTED = frozenset({errno.EBUSY, errno.EXDEV, errno.EPERM, errno.EACCES, errno.EINVAL})

_config: dict = {}


def load_config(path: Path | None = None) -> None:
  """Load config.toml, optionally from a custom path.

  When *path* is given, updates the module-level ``_CONFIG_PATH`` so that
  ``write_section_values`` and ``write_config_section`` persist to the
  same file.  Exits with a clear message if the file is missing.  Lets
  ``tomllib.TOMLDecodeError`` propagate on parse errors.
  """
  global _config, _CONFIG_PATH
  if path is not None:
    _CONFIG_PATH = path
  if not _CONFIG_PATH.exists():
    print(
      f'Error: config.toml not found at {_CONFIG_PATH.resolve()}. '
      'Copy config.example.toml, fill in your API keys, and try again.',
      file=sys.stderr,
    )
    raise SystemExit(1)
  with open(_CONFIG_PATH, 'rb') as f:
    _config = tomllib.load(f)


def get(section: str, key: str) -> str:
  """Return a required string config value.

  Raises ValueError with a descriptive message if the section or key is
  missing, or if the value is an empty string.
  """
  value = _resolve_section(section).get(key)
  if not value:
    raise ValueError(f'Missing required config key [{section}].{key} in config.toml')
  return str(value)


def _resolve_section(section: str) -> dict:
  """Return the config table for a possibly-dotted section name, or {}.

  '[google.auth]' nests as _config['google']['auth'], so any accessor that
  accepts a dotted name has to walk it. get_optional_bool already did; get()
  and get_optional() did not, which meant a dotted section silently read as
  absent rather than failing.
  """
  node: object = _config
  for part in section.split('.'):
    if not isinstance(node, dict):
      return {}
    node = node.get(part, {})
  return node if isinstance(node, dict) else {}


def has_section(section: str) -> bool:
  """Return True if the given top-level section exists in the loaded config."""
  return section in _config


def _toml_str(value: str) -> str:
  """Render a Python string as a TOML basic string, escaping what TOML requires.

  Without this, a value containing a quote or a backslash produces a
  config.toml that no longer parses — and this file holds every credential the
  project has. OAuth tokens (Trakt, Google) reach here unvalidated.
  """
  out = ['"']
  for ch in value:
    if ch == '\\':
      out.append('\\\\')
    elif ch == '"':
      out.append('\\"')
    elif ch == '\n':
      out.append('\\n')
    elif ch == '\r':
      out.append('\\r')
    elif ch == '\t':
      out.append('\\t')
    elif ord(ch) < 0x20 or ord(ch) == 0x7F:
      out.append(f'\\u{ord(ch):04X}')
    else:
      out.append(ch)
  out.append('"')
  return ''.join(out)


def _atomic_write(text: str) -> None:
  """Write *text* to config.toml, atomically where the filesystem allows it.

  Writes a temp file in the same directory, fsyncs it, then os.replace()s it
  over the target so a crash mid-write cannot leave a truncated config.toml.

  Falls back to an in-place write when the rename is refused — notably under
  Docker, where config.toml is a single-file bind mount and os.replace fails
  with EBUSY. The fallback is exactly the previous behaviour, so those installs
  are no worse off than before; every other install gains atomicity.
  """
  try:
    tomllib.loads(text)
  except tomllib.TOMLDecodeError:
    # Neither the candidate nor the parser's message belongs in a log: both
    # can contain credentials. Do this before opening even a temporary file.
    logging.getLogger(__name__).error('Refusing to write invalid TOML to %s', _CONFIG_PATH)
    raise ValueError('Generated config does not parse as TOML') from None

  directory = _CONFIG_PATH.resolve().parent
  try:
    mode = _CONFIG_PATH.stat().st_mode & 0o777
  except OSError:
    mode = 0o600

  fd, tmp_name = tempfile.mkstemp(dir=directory, prefix='.config.toml.', suffix='.tmp')
  tmp = Path(tmp_name)
  try:
    with os.fdopen(fd, 'w') as f:
      f.write(text)
      f.flush()
      os.fsync(f.fileno())
    # mkstemp creates 0600; restore whatever the real file had so we neither
    # widen permissions on a secrets file nor lock out a container user.
    os.chmod(tmp, mode)
    os.replace(tmp, _CONFIG_PATH)
  except OSError as e:
    tmp.unlink(missing_ok=True)
    if e.errno not in _REPLACE_UNSUPPORTED:
      raise
    logging.getLogger(__name__).debug('config: atomic replace unavailable (%s), writing in place', e.strerror)
    _CONFIG_PATH.write_text(text)
  except BaseException:
    tmp.unlink(missing_ok=True)
    raise


def get_optional(section: str, key: str, default: str = '') -> str:
  """Return an optional string config value, or default if absent."""
  value = _resolve_section(section).get(key)
  if value is None:
    return default
  return str(value)


def write_section_values(section: str, values: Mapping[str, str | int]) -> None:
  """Write key-value pairs into [section] in config.toml in-place.

  Updates the in-memory config cache and persists to disk. Prefer an active
  key over a commented example. New keys go at the end of the section.

  Raises FileNotFoundError if config.toml does not exist.
  Raises ValueError if the section header is not found in the file.
  """
  _write_section(section, values, create=False)


def get_timezone() -> ZoneInfo | None:
  """Return the configured timezone, or None to use the system local timezone.

  Reads [scheduler].timezone from config.toml. When absent or empty, returns
  None, which causes datetime.astimezone(None) to fall back to the system
  local timezone (i.e. whatever TZ is set to in the environment).

  Raises ValueError with a clear message if the timezone name is invalid.
  """
  tz_name = get_optional('scheduler', 'timezone')
  if not tz_name:
    return None
  try:
    return ZoneInfo(tz_name)
  except ZoneInfoNotFoundError:
    raise ValueError(
      f'Unknown timezone {tz_name!r} in [scheduler].timezone — '
      'use an IANA name such as "America/Los_Angeles" or "Europe/London"'
    ) from None


def today() -> date:
  """Return the scheduler's calendar date, falling back to the host's local date."""
  return datetime.now(get_timezone()).date()


def get_optional_bool(section: str, key: str, default: bool = False) -> bool:
  """Return an optional boolean config value, or default if absent.

  Uses the raw TOML value rather than casting through str, so TOML booleans
  (e.g. `public = true`) are returned as Python bools correctly.

  Supports dotted section names by traversing nested dicts, matching TOML's
  own nesting.
  """
  value = _resolve_section(section).get(key)
  if value is None:
    return default
  if not isinstance(value, bool):
    # Never coerce. bool() on a dict or a non-empty string is True regardless of
    # what it contains, so `quiet = "false"` and `quiet = { active = false }`
    # would both silently enable the thing the user was trying to turn off.
    print(
      f'Error: [{section}] {key} must be true or false in config.toml, found {value!r}.',
      file=sys.stderr,
    )
    raise SystemExit(1)
  return value


def get_model() -> str:
  """Return the configured display model: 'note' (default) or 'flagship'.

  Reads [scheduler].model from config.toml. Raises ValueError if the value
  is present but not a recognised model name.
  """
  value = get_optional('scheduler', 'model', 'note')
  if value not in ('note', 'flagship'):
    raise ValueError(
      f"Unknown model {value!r} in [scheduler].model — use 'note' (3\u00d715, default) or 'flagship' (6\u00d722)"
    )
  return value


def get_public_mode() -> bool:
  """Return True if public mode is enabled in config.toml.

  Reads [scheduler].public. Defaults to False when absent.
  """
  return get_optional_bool('scheduler', 'public', default=False)


def get_content_enabled() -> set[str] | None:
  """Return the configured content filter, or None if the key is absent.

  Reads [scheduler].content_enabled (a TOML array of strings).
  Returns None when the key is absent (user content loads unconditionally,
  no contrib content loads). When the key is present, returns a set of stems
  (possibly empty) that filters both user and contrib directories: {"*"} to
  enable all, or specific stems such as {"bart", "my_quotes"}.
  """
  scheduler_cfg = _config.get('scheduler', {})
  if 'content_enabled' not in scheduler_cfg:
    return None
  value = scheduler_cfg['content_enabled']
  return set(value) if value else set()


def get_credentials(integration_name: str) -> dict[str, dict[str, Any]]:
  """Return named credentials scoped to the given integration, keyed by credential name.

  Reads webhook.credentials from config. Supports both the standard flat credential
  sections (e.g. [webhook.credentials.plex]) and the nested message namespace
  ([webhook.credentials.message.admin] and [webhook.credentials.message.friend.<name>]).
  """
  creds = _config.get('webhook', {}).get('credentials', {})
  if not isinstance(creds, dict):
    return {}
  result: dict[str, dict[str, Any]] = {}

  # Message credentials live only in the nested namespace as of 2.0 (#431).
  # Returning early rather than also running the flat loop below is what
  # actually removes flat support: a flat [webhook.credentials.<name>] with
  # webhooks = ["message"] would otherwise still authenticate.
  if integration_name == 'message':
    msg_creds = creds.get('message', {})
    if isinstance(msg_creds, dict):
      admin = msg_creds.get('admin')
      if isinstance(admin, dict):
        result['admin'] = admin
      friends = msg_creds.get('friend', {})
      if isinstance(friends, dict):
        for friend_name, friend_data in friends.items():
          # 'admin' always means the owner's credential, never a friend's.
          if isinstance(friend_data, dict) and friend_name != 'admin':
            result[friend_name] = friend_data
    return result

  for name, data in creds.items():
    if isinstance(data, dict) and integration_name in data.get('webhooks', []):
      result[name] = data
  return result


def get_message_friend(name: str) -> dict[str, Any] | None:
  """Return [message.friends.<name>] config dict, or None if not configured."""
  friend = _config.get('message', {}).get('friends', {}).get(name)
  return dict(friend) if isinstance(friend, dict) else None


def _read_statements() -> list[str]:
  """Keep comments and whitespace, grouping multiline values into one editable unit."""
  text = _CONFIG_PATH.read_text()
  # Check the input first. A parse error below then means the statement
  # continues on the next line, including nested arrays or a multiline string.
  try:
    tomllib.loads(text)
  except tomllib.TOMLDecodeError:
    raise ValueError('Cannot edit config.toml until the existing TOML is valid') from None
  if not text:
    return []
  statements: list[str] = []
  pending = ''
  # Only a newline ends a physical TOML line. str.splitlines() also
  # splits Unicode line separators that can appear inside a string.
  for line in text.removesuffix('\n').split('\n'):
    pending += line + '\n'
    try:
      tomllib.loads(pending)
    except tomllib.TOMLDecodeError:
      continue
    statements.append(pending)
    pending = ''
  if pending:
    raise ValueError('Incomplete TOML statement in config.toml')
  return statements


def _section_ranges(statements: list[str]) -> list[tuple[tuple[str, ...], int, int]]:
  """Return each header's path, index and exclusive end. Arrays of tables delimit sections too."""
  starts = [i for i, line in enumerate(statements) if line.lstrip().startswith('[')]
  sections: list[tuple[tuple[str, ...], int, int]] = []
  for start, end in zip(starts, starts[1:] + [len(statements)], strict=False):
    # A standalone header parses into a chain of nested, empty tables.
    # Let tomllib handle quoted components, inner spaces and comments.
    node = tomllib.loads(statements[start])
    path: list[str] = []
    while isinstance(node, dict) and node:
      key, node = next(iter(node.items()))
      path.append(key)
    sections.append((tuple(path) if isinstance(node, dict) else (), start, end))
  return sections


def _render(value: str | int | bool | list[str]) -> str:
  if isinstance(value, bool):
    return 'true' if value else 'false'
  if isinstance(value, list):
    return '[' + ', '.join(_toml_str(item) for item in value) + ']'
  if isinstance(value, int):
    return str(value)
  return _toml_str(value)


def write_config_section(section: str, values: Mapping[str, str | int | bool | list[str]]) -> None:
  """Create-or-update a config section in config.toml.

  Handles dotted section names (e.g. 'webhook.credentials.alice').
  Supports str, int, bool, and list[str] values (lists render as TOML inline arrays).
  Creates the section if absent; inserts it after the last existing section
  that shares the same parent prefix (e.g. 'webhook.credentials.bob' goes
  after 'webhook.credentials.alice'), or appends at end if none exists.
  Separates new sections with a blank line and ensures a trailing newline.
  Updates the in-memory config cache.
  """
  _write_section(section, values, create=True)


def _write_section(section: str, values: Mapping[str, str | int | bool | list[str]], *, create: bool) -> None:
  with _write_lock:
    lines = _read_statements()
    path = tuple(section.split('.'))
    sections = _section_ranges(lines)
    bounds = next(((i, j) for name, i, j in sections if name == path), None)
    if bounds is None:
      if not create:
        raise ValueError(f'No [{section}] section found in config.toml')
      parent = path[:-1]
      end = max((j for name, _, j in sections if parent and name[: len(parent)] == parent), default=len(lines))
      new_lines = [f'[{section}]\n', *(f'{key} = {_render(value)}\n' for key, value in values.items())]
      if end and lines[end - 1].strip():
        new_lines.insert(0, '\n')
      if end < len(lines):
        new_lines.append('\n')
      lines[end:end] = new_lines
    else:
      start, end = bounds
      body = lines[start + 1 : end]
      for key, value in values.items():
        replacement = f'{key} = {_render(value)}\n'
        # Prefer an active key over an example earlier in the same table.
        index = next((i for i, line in enumerate(body) if key in tomllib.loads(line)), None)
        if index is None:
          commented = re.compile(rf'^\s*#\s*{re.escape(key)}\s*=')
          index = next((i for i, line in enumerate(body) if commented.match(line)), None)
        if index is None:
          insert_at = len(body)
          while insert_at and not body[insert_at - 1].strip():
            insert_at -= 1
          body.insert(insert_at, replacement)
        else:
          body[index] = replacement
      lines[start + 1 : end] = body

    _atomic_write(''.join(lines).rstrip('\n') + '\n')

    cache_section(section, values)


def cache_section(section: str, values: Mapping[str, str | int | bool | list[str]]) -> None:
  """Update the cached section without touching disk, including dotted sections."""
  with _write_lock:
    parts = section.split('.')
    d = _config
    for part in parts[:-1]:
      d = d.setdefault(part, {})
    last_part = parts[-1]
    existing = d.get(last_part)
    if isinstance(existing, dict):
      existing.update(values)
    else:
      d[last_part] = dict(values)


def delete_config_section(section: str) -> None:
  """Remove a [section] block from config.toml in-place.

  Removes the section header, all its key-value pairs, and any preceding
  blank-line separator. No-op if the section is not present.

  Raises FileNotFoundError if config.toml does not exist.
  """
  with _write_lock:
    lines = _read_statements()
    path = tuple(section.split('.'))
    bounds = next(((i, j) for name, i, j in _section_ranges(lines) if name == path), None)
    if bounds is None:
      return
    section_start, section_end = bounds

    # Delete the section header through to (but not including) the next section.
    # section_end already covers any trailing blank lines between this section
    # and the next header, so the blank line *before* section_start is preserved
    # as the separator for whatever follows.
    del lines[section_start:section_end]

    # Collapse any double blank lines that could arise (e.g. two separators
    # merging when the deleted section had no preceding blank of its own).
    result: list[str] = []
    prev_blank = False
    for line in lines:
      is_blank = line.strip() == ''
      if is_blank and prev_blank:
        continue
      result.append(line)
      prev_blank = is_blank
    lines = result

    # Strip trailing blank lines left behind when the deleted section was last;
    # ensure the file still ends with exactly one newline.
    while lines and lines[-1].strip() == '':
      lines.pop()
    if lines and not lines[-1].endswith('\n'):
      lines[-1] += '\n'

    _atomic_write(''.join(lines))

    # Update in-memory cache.
    parts = section.split('.')
    d = _config
    for part in parts[:-1]:
      if not isinstance(d.get(part), dict):
        return
      d = d[part]
    d.pop(parts[-1], None)


def get_schedule_override(template_id: str) -> dict:
  """Return schedule overrides for a named template, or {} if not configured.

  template_id is '<file_stem>.<template_name>' (e.g. 'bart.departures').
  Reads from [<file_stem>.schedules.<template_name>] in config.toml.
  """
  parts = template_id.split('.', 1)
  if len(parts) != 2:
    return {}
  section, template_name = parts
  overrides = _config.get(section, {}).get('schedules', {}).get(template_name, {})
  return dict(overrides) if isinstance(overrides, dict) else {}
