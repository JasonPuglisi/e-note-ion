"""Test the release decision offline using real commits and a stub GitHub CLI."""

import os
import subprocess
import sys
from pathlib import Path


def test_release_targets_ci_commit_and_resumes_without_moving_latest(tmp_path: Path) -> None:
  script = Path(__file__).resolve().parents[1] / 'scripts/release-tag.sh'
  output = tmp_path / 'output'
  env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
  env['PATH'] = os.pathsep.join([str(tmp_path), str(Path(sys.executable).parent), env['PATH']])
  env['GITHUB_OUTPUT'] = str(output)
  cli = tmp_path / 'gh'
  cli.write_text(
    '#!/bin/sh\ncase "$2" in\n  view) test -e created ;;\n  create) echo "$@" >> created ;;\n  *) exit 1 ;;\nesac\n'
  )
  cli.chmod(0o700)

  def git(*args: str) -> str:
    return subprocess.check_output(['git', *args], cwd=tmp_path, env=env, text=True).strip()

  def release() -> int:
    output.write_text('')
    return subprocess.run(['bash', script], cwd=tmp_path, env=env).returncode

  git('init', '-q')
  git('config', 'user.name', 'Test')
  git('config', 'user.email', 'test@example.org')
  git('config', 'commit.gpgsign', 'false')
  git('config', 'core.hooksPath', '/dev/null')
  project = tmp_path / 'pyproject.toml'
  project.write_text('[project]\nversion = "1.0.9"\n')
  git('add', 'pyproject.toml')
  git('commit', '-qm', 'base')
  git('tag', 'v1.0.9')
  git('commit', '--allow-empty', '-qm', 'docs')
  assert release() == 0
  assert not output.read_text()
  assert not (tmp_path / 'created').exists()

  project.write_text('[project]\nversion = "1.0.10"\n')
  git('commit', '-qam', 'fix')
  assert release() == 0
  assert output.read_text() == 'tag=v1.0.10\nlatest=true\n'
  creation = (tmp_path / 'created').read_text()
  assert f'--target {git("rev-parse", "HEAD")}' in creation

  git('tag', 'v1.0.10')
  git('tag', 'v1.0.11')
  assert release() == 0
  assert output.read_text() == 'tag=v1.0.10\nlatest=false\n'
  assert (tmp_path / 'created').read_text() == creation

  git('tag', '-f', 'v1.0.10', 'HEAD^')
  assert release() != 0
  assert not output.read_text()
