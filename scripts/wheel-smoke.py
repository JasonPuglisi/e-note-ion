"""Run with the installed wheel in an empty directory, outside the source tree."""

import json
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler

import scheduler
from integrations import message, notion, plex

source = Path(__file__).resolve().parents[1] / 'content' / 'contrib'
bundled = scheduler._BUNDLED_CONTENT
if bundled == source or Path('content').exists():
  raise RuntimeError('Run in an empty directory with a non-editable install')

jobs = BackgroundScheduler()
expected = {f.name for f in source.glob('*.json')}
if not expected or {f.name for f in bundled.glob('*.json')} != expected:
  raise RuntimeError('Bundled JSON files differ from the source distribution')

# Normal discovery logs failures and continues. Load each file directly as
# well, so a missing or malformed template always fails the build.
for name in sorted(expected):
  scheduler._load_file(jobs, bundled / name)

installed = BackgroundScheduler()
scheduler._webhook_private.clear()
scheduler.load_content(installed, content_enabled={'*'})
if not jobs.get_jobs() or {j.id for j in jobs.get_jobs()} != {j.id for j in installed.get_jobs()}:
  raise RuntimeError('The installed scheduler did not discover every bundled job')

for path in [message._MESSAGE_JSON_PATH, notion._NOTION_JSON_PATH, plex._PLEX_JSON_PATH]:
  if not json.loads(path.read_text())['templates'] or not scheduler._webhook_private[path.stem]:
    raise RuntimeError(f'Missing webhook content or privacy flags for {path.name}')
print(f'Loaded {len(expected)} bundled files and {len(installed.get_jobs())} jobs from the installed wheel')
