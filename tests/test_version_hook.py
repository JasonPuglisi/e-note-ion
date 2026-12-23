"""Exercise the pre-commit hook against an isolated Git index."""

import os
import subprocess
from pathlib import Path


def test_version_hook_uses_staged_version_and_branch_base(tmp_path: Path) -> None:
  hook = Path(__file__).resolve().parents[1] / 'scripts/check-version-bump.sh'
  env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}

  def git(*args: str) -> None:
    subprocess.run(['git', *args], cwd=tmp_path, env=env, check=True)

  def passes() -> bool:
    return subprocess.run([hook], cwd=tmp_path, env=env).returncode == 0

  git('init', '-q')
  git('config', 'user.name', 'Test')
  git('config', 'user.email', 'test@example.org')
  git('config', 'commit.gpgsign', 'false')
  git('config', 'core.hooksPath', '/dev/null')
  project = tmp_path / 'pyproject.toml'
  project.write_text('version = "1.0.0"\n')
  git('add', '.')
  git('commit', '-qm', 'base')
  git('update-ref', 'refs/remotes/origin/main', 'HEAD')

  (tmp_path / 'tests').mkdir()
  (tmp_path / 'tests' / 'test_example.py').touch()
  git('add', '.')
  assert passes()
  source = tmp_path / 'source.py'
  source.touch()
  git('add', '.')
  project.write_text('version = "1.0.1"\n')
  assert not passes()  # the bump is still unstaged
  git('add', '.')
  assert passes()
  git('commit', '-qm', 'bump')
  source.write_text('x = 1\n')
  git('add', '.')
  assert passes()  # follow-up on the same branch
