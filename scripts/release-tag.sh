#!/usr/bin/env bash
# Run from a full checkout of the commit that passed CI. Reuse a tag only
# for the exact same commit. Retrying an older release must not move aliases.
set -euo pipefail

version_at() {
  git show "$1:pyproject.toml" | python3 -c 'import sys, tomllib; print(tomllib.load(sys.stdin.buffer)["project"]["version"])'
}

version=$(version_at HEAD)
previous=$(version_at HEAD^)
if [[ "$version" == "$previous" ]]; then
  exit 0
fi

if [[ ! "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo 'Expected a stable major.minor.patch release.' >&2
  exit 1
fi

tag=v$version
commit=$(git rev-parse HEAD)
if git show-ref --verify --quiet "refs/tags/$tag" && [[ "$(git rev-list -1 "refs/tags/$tag")" != "$commit" ]]; then
  echo "$tag already refers to a different commit." >&2
  exit 1
fi

newest=$(
  { git tag --list; echo "$tag"; } |
    grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | sort -V | tail -1
)
latest=false
if [[ "$tag" == "$newest" ]]; then
  latest=true
fi

if ! gh release view "$tag" >/dev/null; then
  gh release create "$tag" --target "$commit" --generate-notes --title "$tag" --latest="$latest"
fi

# Existing releases still need both publishers in case an earlier run failed.
printf 'tag=%s\nlatest=%s\n' "$tag" "$latest" >> "$GITHUB_OUTPUT"
