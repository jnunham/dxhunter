#!/usr/bin/env bash
# Pulls the latest release, backs up, rebuilds; rolls back if startup fails.
source "$(dirname "$0")/lib.sh"
[[ -d .git ]] || { echo "Not a git checkout. Copy the new release over this folder and run ./install.sh"; exit 1; }
[[ -z "$(git status --porcelain --untracked-files=no)" ]] || { echo "Local source edits found. Upgrade stopped."; exit 1; }
previous=$(git rev-parse HEAD)
git pull --ff-only
target=$(git rev-parse HEAD)
if [[ $target == "$previous" ]]; then echo "Already up to date ($target)"; exit 0; fi
running && bash ./backup.sh
if ! compose up -d --build --wait; then
  echo "New release failed to start. Rolling back to $previous…"
  git checkout -q "$previous"
  compose up -d --build --wait
  echo "Rolled back. Your pre-upgrade backup is in ./backups. Return to the branch later with: git checkout -"
  exit 1
fi
echo "Upgraded DX Hunter to $target"
