# tests/test_docs_lint.py
#
# Docs linter — catches docs and config that have to change together but that
# nothing else ties to each other. Content schedules and the tables in
# content/README.md are covered by test_schedule_lint.py.

import json
import re
from pathlib import Path

import pytest

import scheduler
from tests.integrations.conftest import _INTEGRATION_VARS

_ROOT = Path(__file__).parent.parent
_CONTRIB_DIR = _ROOT / 'content' / 'contrib'
_SKILLS_DIR = _ROOT / '.agents' / 'skills'

_CONTRIB_FILES = sorted(_CONTRIB_DIR.glob('*.json'))
_SKILLS = sorted(p.name for p in _SKILLS_DIR.iterdir() if p.is_dir())
_TEST_VARS = {var for var, _ in _INTEGRATION_VARS}


@pytest.mark.parametrize('path', _CONTRIB_FILES, ids=lambda p: p.stem)
def test_contrib_has_sidecar_doc(path: Path) -> None:
  """Every contrib JSON needs a <name>.md with setup instructions."""
  assert path.with_suffix('.md').exists(), f'missing content/contrib/{path.stem}.md — start from TEMPLATE.md'


@pytest.mark.parametrize('path', _CONTRIB_FILES, ids=lambda p: p.stem)
def test_contrib_integrations_are_registered(path: Path) -> None:
  """Every integration a contrib template names must be one the scheduler loads."""
  templates = json.loads(path.read_text())['templates'].values()
  used = {t['integration'] for t in templates if 'integration' in t}
  assert used <= scheduler._KNOWN_INTEGRATIONS, f'add to _KNOWN_INTEGRATIONS: {used - scheduler._KNOWN_INTEGRATIONS}'


@pytest.mark.parametrize(
  'file,pattern',
  [
    ('.env.example', r'^([A-Z_]+)='),
    ('.github/workflows/ci.yml', r'^\s+([A-Z_]+): \$\{\{ (?:secrets|vars)\.\1 \}\}'),
    ('README.md', r'^\| `([A-Z_]+)` \|'),
  ],
)
def test_integration_test_vars_in_sync(file: str, pattern: str) -> None:
  """Integration test keys must match _INTEGRATION_VARS everywhere they're listed."""
  found = set(re.findall(pattern, (_ROOT / file).read_text(), re.MULTILINE))
  assert found == _TEST_VARS, f'{file} — missing: {_TEST_VARS - found}, extra: {found - _TEST_VARS}'


def test_integration_tests_only_require_listed_vars() -> None:
  """Every variable a require_env marker names must be in _INTEGRATION_VARS."""
  used: set[str] = set()
  for path in (_ROOT / 'tests' / 'integrations').glob('test_*.py'):
    for args in re.findall(r'require_env\(([^)]*)\)', path.read_text()):
      used |= set(re.findall(r"'([A-Z_]+)'", args))
  assert used <= _TEST_VARS, f'add to _INTEGRATION_VARS: {used - _TEST_VARS}'


@pytest.mark.parametrize('name', _SKILLS)
def test_skill_is_discoverable(name: str) -> None:
  """Each skill's name matches its folder, and Claude Code's symlink points at it."""
  skill = _SKILLS_DIR / name / 'SKILL.md'
  assert re.search(rf'^name: {re.escape(name)}$', skill.read_text(), re.MULTILINE)
  link = _ROOT / '.claude' / 'skills' / name
  assert link.is_symlink() and link.resolve() == skill.parent.resolve(), f'link .claude/skills/{name} to it'
