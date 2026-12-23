#!/usr/bin/env bash
# Pre-commit sees only this commit. A branch can already have bumped the
# version in an earlier commit, so compare the index with its fork point.
set -euo pipefail

if git diff --cached --quiet -- '*.py' '*.json' ':!tests/**'; then
  exit 0
fi

base=$(git merge-base HEAD origin/main) || {
  echo 'Cannot find the merge base with origin/main. Fetch main and try again.' >&2
  exit 1
}
version_at() {
  git show "$1:pyproject.toml" | sed -n 's/^version = "\(.*\)"$/\1/p'
}

index_version=$(version_at '')
base_version=$(version_at "$base")
if [[ -n "$index_version" && -n "$base_version" && "$index_version" != "$base_version" ]]; then
  exit 0
fi

echo "Version bump missing. Update pyproject.toml and uv.lock on this branch before committing." >&2
exit 1
