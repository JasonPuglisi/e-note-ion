# integrations/vestaboard.py
#
# Vestaboard API client — supports both the Note (3×15) and Flagship (6×22).
#   get_state() — reads the current board layout.
#   set_state() — renders a content template and writes it to the board.
#
# Set the module-level `model` variable before making any calls to select the
# board type. It defaults to VestaboardModel.NOTE.
#
# The Read/Write API lives at https://rw.vestaboard.com. Both GET and POST
# use the X-Vestaboard-Read-Write-Key header for authentication. A POST body
# is a raw JSON array-of-arrays of integer character codes with no wrapper key.

import json
import logging
import random
import re
import threading
import time
import unicodedata
from enum import Enum
from typing import Literal

import requests

logger = logging.getLogger(__name__)

# --- API configuration ---

_HOST = 'https://rw.vestaboard.com'


def _get_headers() -> dict[str, str | bytes]:
  """Return the auth headers for the Vestaboard API.

  Imports config inside the function so the module can be imported without a
  config file present (e.g. in tests that don't exercise the API).
  """
  import config as _config_mod

  api_key = _config_mod.get('vestaboard', 'api_key')
  return {
    'X-Vestaboard-Read-Write-Key': api_key,
    'Content-Type': 'application/json',
  }


# --- Board model ---


class VestaboardModel(Enum):
  NOTE = (3, 15)  # Vestaboard Note:     3 rows × 15 columns
  FLAGSHIP = (6, 22)  # Vestaboard Flagship: 6 rows × 22 columns

  def __init__(self, rows: int, cols: int) -> None:
    self.rows = rows
    self.cols = cols


# Active board model. Set this before calling get_state() or set_state().
model: VestaboardModel = VestaboardModel.NOTE


# --- Character codes ---
# https://docs.vestaboard.com/docs/characterCodes
#
# Index = character code, value = canonical display character.
# Empty string marks reserved or unused code positions.
_CHAR_MAP: tuple[str, ...] = (
  ' ',  # 0   blank
  'A',
  'B',
  'C',
  'D',
  'E',
  'F',
  'G',
  'H',
  'I',
  'J',
  'K',
  'L',
  'M',  # 1-13
  'N',
  'O',
  'P',
  'Q',
  'R',
  'S',
  'T',
  'U',
  'V',
  'W',
  'X',
  'Y',
  'Z',  # 14-26
  '1',
  '2',
  '3',
  '4',
  '5',
  '6',
  '7',
  '8',
  '9',
  '0',  # 27-36
  '!',
  '@',
  '#',
  '$',
  '(',
  ')',  # 37-42
  '',
  '-',
  '',
  '+',
  '&',
  '=',
  ';',
  ':',  # 43-50
  '',
  "'",
  '"',
  '%',
  ',',
  '.',  # 51-56
  '',
  '',
  '/',
  '?',
  '',  # 57-61
  '❤',  # 62  ❤ (Note) / ° (Flagship)
)

# ANSI terminal representations for color chip codes 63-71.
# Code 71 (filled) is board-color-dependent and handled separately.
_COLOR_DISPLAY: tuple[str, ...] = (
  '\033[38;2;194;57;35m▉',  # 63 red
  '\033[38;2;236;116;36m▉',  # 64 orange
  '\033[38;2;254;179;54m▉',  # 65 yellow
  '\033[38;2;58;140;66m▉',  # 66 green
  '\033[38;2;48;118;202m▉',  # 67 blue
  '\033[38;2;93;47;124m▉',  # 68 violet
  '\033[38;2;255;255;255m▉',  # 69 white
  '\033[38;2;0;0;0m▉',  # 70 black
)

# Reverse lookup for encoding: character → code.
# The heart has two Unicode representations; both map to 62.
# On the Flagship, code 62 is a degree sign, so '°' also maps to 62.
_CHAR_CODES: dict[str, int] = {ch: code for code, ch in enumerate(_CHAR_MAP) if ch}
_CHAR_CODES['❤️'] = 62  # U+2764 + U+FE0F variation selector
_CHAR_CODES['°'] = 62  # degree sign on the Flagship (same code as ❤ on Note)

# Truncation strategy: how to shorten a line that exceeds model.cols.
#   hard          — cut at the column limit, mid-word if necessary (default)
#   word          — cut at the last full word that fits
#   ellipsis      — truncate each line to one row with '...' (no wrapping; preserves fixed layouts)
#   wrap_ellipsis — word-wrap across rows first; append '...' to the last row only if rows overflow
TruncationStrategy = Literal['hard', 'word', 'ellipsis', 'wrap_ellipsis']

# Short color tags usable in format strings and integration output.
# Each tag is exactly 3 characters and encodes to a Vestaboard color square.
_COLOR_TAGS: dict[str, int] = {
  '[R]': 63,  # red
  '[O]': 64,  # orange
  '[Y]': 65,  # yellow
  '[G]': 66,  # green
  '[B]': 67,  # blue
  '[V]': 68,  # violet
  '[W]': 69,  # white
  '[K]': 70,  # black
}

# Sentinels for brace escaping in _expand_format. These bytes cannot appear
# in user-supplied content, so they serve as safe placeholders for {{ and }}.
_ESC_BRACE_OPEN = '\x00'  # replacement for {{ (escaped literal {)
_ESC_BRACE_CLOSE = '\x01'  # replacement for }} (escaped literal })


# Approximate unsupported characters before measuring and wrapping text.
_DISPLAY_REPLACEMENTS = str.maketrans(
  {
    # These letters have no ASCII decomposition. Expand them before measuring the row.
    'Ø': 'O',
    'ø': 'o',
    'Æ': 'AE',
    'æ': 'ae',
    'Œ': 'OE',
    'œ': 'oe',
    'Ł': 'L',
    'ł': 'l',
    'Đ': 'D',
    'đ': 'd',
    'Ð': 'D',
    'ð': 'd',
    'Þ': 'TH',
    'þ': 'th',
    'ı': 'i',
    '×': 'X',
    '‐': '-',
    '‑': '-',
    '−': '-',
    '\u2018': "'",  # ' left single quotation mark
    '\u2019': "'",  # ' right single quotation mark
    '\u201a': "'",  # ‚ single low-9 quotation mark
    '\u201b': "'",  # ‛ single high-reversed-9 quotation mark
    '\u2032': "'",  # ′ prime
    '\u201c': '"',  # " left double quotation mark
    '\u201d': '"',  # " right double quotation mark
    '\u201e': '"',  # „ double low-9 quotation mark
    '\u201f': '"',  # ‟ double high-reversed-9 quotation mark
    '\u2033': '"',  # ″ double prime
    '\u2012': '-',  # ‒ figure dash
    '\u2013': '-',  # – en dash
    '\u2014': '-',  # — em dash
    '\u2015': '-',  # ― horizontal bar
    '\u2026': '...',  # … horizontal ellipsis
  }
)


def _next_token(text: str, i: int) -> tuple[str, int]:
  """Return (raw_token, chars_consumed) for the source token starting at i.

  Recognises multi-char sequences in priority order:
    ❤️  (2 chars)      — 1 display char; encodes to code 62
    [X] color tag      — 1 display char; encodes to a color square
    [[X]] escaped tag  — 3 display chars; encodes as literal [, X, ]
    any single char    — 1 display char
  """
  if text[i : i + 2] == '❤️':
    return ('❤️', 2)
  tag3 = text[i : i + 3]
  if tag3 in _COLOR_TAGS:
    return (tag3, 3)
  if (
    text[i : i + 2] == '[[' and i + 4 < len(text) and f'[{text[i + 2]}]' in _COLOR_TAGS and text[i + 3 : i + 5] == ']]'
  ):
    return (text[i : i + 5], 5)
  return (text[i], 1)


# --- Board color ---


class VestaboardColor(Enum):
  BLACK = 0  # standard black board: code 71 (filled) renders white
  WHITE = 1  # white board: code 71 (filled) renders black


# --- Rendering ---


def _display_char(code: int, color: VestaboardColor = VestaboardColor.BLACK) -> str:
  if code < len(_CHAR_MAP):
    ch = _CHAR_MAP[code]
    if ch == '❤':
      # Note: red heart. Flagship: degree sign (same code, different glyph).
      return '\033[38;2;194;57;35m❤' if model is VestaboardModel.NOTE else '°'
    return ch
  color_idx = code - 63
  if 0 <= color_idx < len(_COLOR_DISPLAY):
    return _COLOR_DISPLAY[color_idx]
  if code == 71:
    return '\033[38;2;255;255;255m▉' if color is VestaboardColor.BLACK else '\033[38;2;0;0;0m▉'
  return '?'


def render_grid(
  grid: list[list[int]],
  color: VestaboardColor = VestaboardColor.BLACK,
) -> str:
  """Render a character code grid as a bordered string for console output."""
  bar = '─' * (model.cols + 2)
  lines = [f'┌{bar}┐']
  for row in grid:
    cells = ''.join(f'{_display_char(x, color)}\033[0m' for x in row)
    lines.append(f'│ {cells} │')
  lines.append(f'└{bar}┘')
  return '\n'.join(lines)


# Single-letter codes for color squares, used by render_grid_text for a
# column-aligned, ANSI-free preview (one character per tile).
_COLOR_LETTERS: dict[int, str] = {63: 'R', 64: 'O', 65: 'Y', 66: 'G', 67: 'B', 68: 'V', 69: 'W', 70: 'K'}


def render_grid_text(grid: list[list[int]]) -> str:
  """Render a character-code grid as plain, ANSI-free text (no border).

  One character per tile so rows stay column-aligned: letters/digits/punctuation
  map to their characters, blanks to spaces, color squares to a single letter
  (R/O/Y/G/B/V/W/K), code 71 (filled) to '#', and code 62 to the model glyph
  ('°' on the Flagship, '❤' on the Note). Intended for machine-readable output
  such as the /state endpoint, where ANSI escapes are undesirable.
  """
  rows: list[str] = []
  for row in grid:
    cells: list[str] = []
    for code in row:
      if code in _COLOR_LETTERS:
        cells.append(_COLOR_LETTERS[code])
      elif code == 71:
        cells.append('#')
      elif code == 62:
        cells.append('°' if model is VestaboardModel.FLAGSHIP else '❤')
      elif 0 <= code < len(_CHAR_MAP) and _CHAR_MAP[code]:
        cells.append(_CHAR_MAP[code])
      else:
        cells.append(' ')
    rows.append(''.join(cells))
  return '\n'.join(rows)


# --- State ---


class VestaboardState:
  """Snapshot of the current board layout returned by get_state()."""

  def __init__(
    self,
    state: dict,
    color: VestaboardColor = VestaboardColor.BLACK,
  ) -> None:
    current = state['currentMessage']
    self.id: str = current['id']
    self.appeared: int | str = current['appeared']  # int (virtual) or str (physical)
    self.layout: list[list[int]] = json.loads(current['layout'])
    self.color = color

  def __str__(self) -> str:
    return render_grid(self.layout, self.color)


# --- API calls ---

# Minimum seconds between consecutive Vestaboard requests. The Vestaboard
# backend (or the physical board itself) returns 500 when hit with multiple
# writes in rapid succession — see issue #513 for the root-cause analysis.
# Gating every call at the client layer prevents cron-boundary bursts from
# triggering these self-inflicted failures.
_MIN_POST_INTERVAL = 3.0
_last_post_time: float = 0.0
_post_gate_lock = threading.Lock()


def _await_post_gate() -> None:
  """Block until _MIN_POST_INTERVAL has elapsed since the last request start.

  Thread-safe. Updates _last_post_time to the post-wait monotonic time so the
  next call measures from "this request is starting now". The first call
  after process start does not wait.
  """
  global _last_post_time
  with _post_gate_lock:
    if _last_post_time > 0:
      elapsed = time.monotonic() - _last_post_time
      if elapsed < _MIN_POST_INTERVAL:
        wait = _MIN_POST_INTERVAL - elapsed
        logger.debug('Vestaboard pacing gate: waiting %.1fs', wait)
        time.sleep(wait)
    _last_post_time = time.monotonic()


# --- Last-sent grid cache (for the read-side /state endpoint) ---
# Updated on every successful set_state_raw so the read-side endpoint can serve
# the current board content without an extra (rate-limited) API round-trip.
_last_grid: list[list[int]] | None = None
_last_grid_at: float = 0.0  # epoch seconds (time.time()) of the last cache update
_last_grid_lock = threading.Lock()


def _cache_grid(grid: list[list[int]]) -> None:
  """Store a copy of the last grid written to the board, with a timestamp."""
  global _last_grid, _last_grid_at
  with _last_grid_lock:
    _last_grid = [row[:] for row in grid]
    _last_grid_at = time.time()


def get_cached_grid() -> tuple[list[list[int]] | None, float]:
  """Return (a copy of the last grid sent to the board, epoch timestamp).

  Returns (None, 0.0) if nothing has been written since process start.
  """
  with _last_grid_lock:
    if _last_grid is None:
      return None, 0.0
    return [row[:] for row in _last_grid], _last_grid_at


def get_state(color: VestaboardColor = VestaboardColor.BLACK) -> VestaboardState:
  """Fetch and return the current board state.

  Retries transparently on 429 and 5xx errors in _RETRYABLE_STATUS, sharing
  the same retry budget as set_state_raw.
  """
  _await_post_gate()
  for attempt in range(1 + _MAX_TRANSIENT_RETRIES):
    r = requests.get(_HOST, headers=_get_headers(), timeout=10)
    if r.status_code == 404:
      raise EmptyBoardError('board has no current message')
    if r.status_code in _RETRYABLE_STATUS:
      if attempt < _MAX_TRANSIENT_RETRIES:
        delay = _TRANSIENT_BACKOFF * 2**attempt
        logger.warning(
          'Vestaboard %d %s; retrying in %.0fs (attempt %d/%d)',
          r.status_code,
          r.reason,
          delay,
          attempt + 1,
          _MAX_TRANSIENT_RETRIES,
        )
        time.sleep(delay)
        continue
      raise requests.HTTPError(
        f'Vestaboard API error: {r.status_code} {r.reason} (exhausted {_MAX_TRANSIENT_RETRIES} retries)',
        response=r,
      )
    try:
      r.raise_for_status()
    except requests.HTTPError:
      raise requests.HTTPError(f'Vestaboard API error: {r.status_code} {r.reason}') from None
    return VestaboardState(r.json(), color)
  raise RuntimeError('unreachable')  # pragma: no cover


# --- Encoding ---


def _encode_char(ch: str) -> int:
  """Map a single character to its Vestaboard code (0 = blank if unknown).

  Accented and diacritic characters are normalized via NFKD decomposition
  before lookup: ï → i, é → e, ñ → n, ü → u, etc.
  """
  normalized = unicodedata.normalize('NFKD', ch).encode('ascii', 'ignore').decode('ascii')
  return _CHAR_CODES.get((normalized or ch).upper(), 0)


def _strip_unsupported(text: str) -> str:
  """Remove characters that have no Vestaboard display mapping.

  Characters that NFKD-normalize to nothing and are not in _CHAR_CODES
  (e.g. hiragana, katakana, CJK, other non-Latin scripts) are dropped.
  Only keep the glyph that code 62 displays on this model.
  Multiple spaces produced by stripping are collapsed to one, and
  leading/trailing whitespace is removed.
  """
  text = text.translate(_DISPLAY_REPLACEMENTS)
  if model is VestaboardModel.NOTE:
    text = text.replace('°', '')
  else:
    text = text.replace('❤️', '').replace('❤', '')
  tokens: list[str] = []
  i = 0
  while i < len(text):
    tok, consumed = _next_token(text, i)
    i += consumed
    if tok in (' ', '❤️') or tok in _COLOR_TAGS or len(tok) == 5:  # space, emoji, color tag, escaped tag
      tokens.append(tok)
    else:
      normalized = unicodedata.normalize('NFKD', tok).encode('ascii', 'ignore').decode('ascii')
      if (normalized or tok).upper() in _CHAR_CODES:
        tokens.append(tok)
      # else: drop — no mapping exists (hiragana, katakana, CJK, etc.)
  return re.sub(r' +', ' ', ''.join(tokens)).strip()


def _encode_line(text: str) -> list[int]:
  """Encode a text string into a row of model.cols integer character codes.

  Handles the two-character ❤️ emoji sequence, three-character color tags
  (e.g. [G], [R]), and five-character escaped color tags (e.g. [[G]] encodes
  as literal [, G, ] rather than a color square). Output is truncated to
  model.cols characters and zero-padded on the right.
  """
  cols = model.cols
  codes: list[int] = []
  i = 0
  while i < len(text) and len(codes) < cols:
    tok, consumed = _next_token(text, i)
    i += consumed
    if tok == '❤️':
      codes.append(62)
    elif tok in _COLOR_TAGS:
      codes.append(_COLOR_TAGS[tok])
    elif len(tok) == 5:  # escaped color tag [[X]]: emit [, X, ] individually
      for ch in ('[', tok[2], ']'):
        if len(codes) < cols:
          codes.append(_encode_char(ch))
    else:
      codes.append(_encode_char(tok))
  codes += [0] * (cols - len(codes))
  return codes


def _expand_format(
  fmt: list[str],
  variables: dict[str, list],
) -> list[str]:
  """Expand a format list into concrete lines by substituting {variable}
  placeholders.

  A format entry that is exactly '{variable}' is replaced by all lines from
  the chosen option (which may expand a single entry into multiple output
  lines). An inline '{variable}' within other text is replaced by the first
  line of the chosen option.

  Options are chosen at random.

  Brace escaping: '{{' and '}}' produce literal '{' and '}' without
  triggering variable substitution. Color tag escaping is handled by
  _encode_line (see [[X]] in _next_token).
  """
  chosen: dict[str, list[str]] = {name: random.choice(options) for name, options in variables.items()}  # nosec B311  # template variable option selection, not a security context

  def _sub(match: re.Match[str]) -> str:
    opt = chosen.get(match.group(1), [''])
    return opt[0] if opt else ''

  lines: list[str] = []
  for entry in fmt:
    # Replace escaped braces with sentinels so they survive regex processing.
    entry = entry.replace('{{', _ESC_BRACE_OPEN).replace('}}', _ESC_BRACE_CLOSE)
    m = re.fullmatch(r'\{(\w+)\}', entry.strip())
    if m:
      # Whole-line variable: expand to all lines of the chosen option.
      lines.extend(chosen.get(m.group(1), ['']))
    else:
      # Inline substitution: use first line of the chosen option.
      result = re.sub(r'\{(\w+)\}', _sub, entry)
      lines.append(result.replace(_ESC_BRACE_OPEN, '{').replace(_ESC_BRACE_CLOSE, '}'))

  return lines


def display_len(text: str) -> int:
  """Count display characters, treating ❤️ and color tags as single chars.

  Escaped color tags (e.g. [[G]]) count as 3 display chars (literal [, G, ]).
  """
  count = 0
  i = 0
  while i < len(text):
    tok, consumed = _next_token(text, i)
    i += consumed
    count += 3 if len(tok) == 5 else 1
  return count


# Trailing chars stripped before appending '...' on ellipsis truncation.
# Includes separator punctuation (hyphen, colon, comma, semicolon, en/em dash),
# quotes (a cut after a closing quote reads as '... '... '), and whitespace.
# Sentence terminators (. ! ?) are intentionally excluded — stripping them
# would mangle valid abbreviations like 'U.S.', and a finished sentence
# followed by truncation is rare in this codebase's content formats.
_ELLIPSIS_TRIM_CHARS = ' \t-:,;\'"–—'


def trim_for_ellipsis(s: str) -> str:
  """Strip trailing whitespace and separator punctuation before appending '...'."""
  return s.rstrip(_ELLIPSIS_TRIM_CHARS)


def truncate_line(
  text: str,
  max_cols: int,
  strategy: TruncationStrategy = 'hard',
) -> str:
  """Truncate text to at most max_cols display characters.

  Strategies:
    hard     — cut at the column limit, mid-word if necessary.
    word     — cut at the last full word boundary that fits.
    ellipsis — cut at the column limit (hard cut) and append '...'.

  Multi-char tokens (❤️, color tags, escaped color tags) are never split.
  Escaped color tags (e.g. [[G]]) count as 3 display chars and are treated
  as atomic: if they don't fit entirely, they are dropped as a unit.
  """
  if display_len(text) <= max_cols:
    return text
  target = max_cols - (3 if strategy == 'ellipsis' else 0)
  result: list[str] = []
  last_word_end = -1  # len(result) just before the most recent space
  count = 0
  i = 0
  while i < len(text) and count < target:
    tok, consumed = _next_token(text, i)
    tok_display = 3 if len(tok) == 5 else 1
    if count + tok_display > target:
      break
    if tok_display == 1 and tok == ' ' and strategy == 'word':
      last_word_end = len(result)
    result.append(tok)
    i += consumed
    count += tok_display
  if strategy == 'ellipsis':
    return trim_for_ellipsis(''.join(result)) + '...'
  if strategy == 'hard' or last_word_end < 0:
    return ''.join(result)
  # If the loop exited right at a word boundary (next char is a space or end
  # of text), the full result is valid — don't trim the last word.
  if result and result[-1] != ' ' and (i >= len(text) or text[i] == ' '):
    return ''.join(result)
  return ''.join(result[:last_word_end])


def _wrap_lines(
  lines: list[str],
  truncation: TruncationStrategy = 'hard',
) -> list[str]:
  """Word-wrap lines to fit model.cols, returning at most model.rows lines.

  Each input line is split on spaces and words are packed greedily into rows.
  A word that alone exceeds model.cols is truncated using `truncation`. Lines
  are never joined together — wrapping only splits; short lines pass through
  unchanged.

  When `truncation` is 'ellipsis': long lines are truncated to one row with
  '...' rather than wrapped. This preserves fixed-layout templates where each
  format entry must occupy exactly one row.

  When `truncation` is 'wrap_ellipsis': lines are word-wrapped normally across
  rows; if the total result exceeds model.rows, '...' is appended to the last
  kept row. Use this for free-form text that should fill available rows before
  truncating.
  """
  cols = model.cols
  result: list[str] = []
  for line in lines:
    line = _strip_unsupported(line)
    if display_len(line) <= cols:
      result.append(line)
      continue
    if truncation == 'ellipsis':
      result.append(truncate_line(line, cols, 'ellipsis'))
      continue
    words = line.split(' ')
    current: list[str] = []
    current_len = 0
    for word in words:
      word_len = display_len(word)
      if word_len > cols:
        # Word alone won't fit: flush current row, then truncate the word.
        if current:
          result.append(' '.join(current))
          current = []
          current_len = 0
        result.append(truncate_line(word, cols, 'hard'))
        continue
      if not current:
        current = [word]
        current_len = word_len
      elif current_len + 1 + word_len <= cols:
        current.append(word)
        current_len += 1 + word_len
      else:
        result.append(' '.join(current))
        current = [word]
        current_len = word_len
    if current:
      result.append(' '.join(current))
  if truncation == 'wrap_ellipsis' and len(result) > model.rows:
    result = result[: model.rows]
    # Truncate the last kept row to cols-3 (hard cut) then append '...',
    # even if it already fits in cols — there is content beyond it.
    result[-1] = truncate_line(result[-1], cols - 3, 'hard').rstrip() + '...'
  return result[: model.rows]


def _build_grid(lines: list[str]) -> list[list[int]]:
  """Encode lines into a model.rows × model.cols integer grid.

  Expects lines already wrapped and truncated to model.rows by _wrap_lines.
  Missing rows are filled with blanks.
  """
  grid = [_encode_line(line) for line in lines[: model.rows]]
  while len(grid) < model.rows:
    grid.append([0] * model.cols)
  return grid


# --- Writing ---

# Unified retry policy for transient Vestaboard failures. A single combined
# budget covers both 429 (rate limit) and 5xx (server errors) — retrying is
# the same mechanism in both cases, and keeping a single counter means the
# worst-case blocking window is bounded regardless of which status a send
# bounces on. Base delay 5s is intentionally larger than _MIN_POST_INTERVAL
# so a retry is strictly more conservative than a normal next-send.
_MAX_TRANSIENT_RETRIES = 3  # retries after the initial attempt (4 total)
_TRANSIENT_BACKOFF = 5.0  # base delay in seconds; doubles each attempt
_RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})


class BoardLockedError(Exception):
  """Raised when the Vestaboard returns 423 (rate-limited or quiet hours)."""


class DuplicateContentError(Exception):
  """Raised when set_state() POSTs the same content already on the board (HTTP 409)."""


class EmptyBoardError(Exception):
  """Raised when get_state() finds no message on a fresh board (HTTP 404)."""


def render(
  templates: list[dict],
  variables: dict[str, list],
  truncation: TruncationStrategy = 'hard',
) -> list[list[int]]:
  """Render a template into a character code grid without sending to the board.

  `templates` is the list of {"format": [...]} objects from the content JSON.
  One entry is chosen at random each time.

  Returns a model.rows × model.cols grid of integer character codes.
  """
  template = random.choice(templates)  # nosec B311  # template selection, not a security context
  lines = _expand_format(template['format'], variables)
  lines = _wrap_lines(lines, truncation)
  grid = _build_grid(lines)
  logger.debug(render_grid(grid))
  return grid


def set_state_raw(grid: list[list[int]]) -> None:
  """Write a pre-rendered character code grid to the Vestaboard.

  Raises BoardLockedError on HTTP 423, DuplicateContentError on HTTP 409.
  Retries transparently on 429 and 5xx errors in _RETRYABLE_STATUS, using a
  shared retry budget (see _MAX_TRANSIENT_RETRIES). All other HTTP errors
  raise requests.exceptions.HTTPError.
  """
  _await_post_gate()
  for attempt in range(1 + _MAX_TRANSIENT_RETRIES):
    r = requests.post(_HOST, json=grid, headers=_get_headers(), timeout=10)
    if r.status_code == 409:
      raise DuplicateContentError('board already shows this content')
    if r.status_code == 423:
      raise BoardLockedError('board is locked (rate-limited or quiet hours)')
    if r.status_code in _RETRYABLE_STATUS:
      if attempt < _MAX_TRANSIENT_RETRIES:
        delay = _TRANSIENT_BACKOFF * 2**attempt
        logger.warning(
          'Vestaboard %d %s; retrying in %.0fs (attempt %d/%d)',
          r.status_code,
          r.reason,
          delay,
          attempt + 1,
          _MAX_TRANSIENT_RETRIES,
        )
        time.sleep(delay)
        continue
      raise requests.HTTPError(
        f'Vestaboard API error: {r.status_code} {r.reason} (exhausted {_MAX_TRANSIENT_RETRIES} retries)',
        response=r,
      )
    try:
      r.raise_for_status()
    except requests.HTTPError:
      raise requests.HTTPError(f'Vestaboard API error: {r.status_code} {r.reason}') from None
    _cache_grid(grid)
    return


def set_state(
  templates: list[dict],
  variables: dict[str, list],
  truncation: TruncationStrategy = 'hard',
) -> None:
  """Render a template and write it to the Vestaboard.

  Convenience wrapper that calls render() then set_state_raw().

  Raises BoardLockedError on HTTP 423 so the caller can decide whether to
  retry. All other HTTP errors raise requests.exceptions.HTTPError.
  """
  grid = render(templates, variables, truncation)
  set_state_raw(grid)
