#!/bin/sh
set -eu

cd "$(dirname "$0")/.."

if [ -n "$(git status --porcelain)" ]; then
    echo "Commit or stash all changes before releasing." >&2
    exit 1
fi

echo "Building release..."
./scripts/build.sh

echo "Commit release..."
if [ -n "$(git status --porcelain)" ]; then
  git add .
  git commit --message "chore: release latest"
fi

echo "Publishing release..."
git tag --force --message "Release latest" latest HEAD
git push --atomic origin HEAD +refs/tags/latest:refs/tags/latest
