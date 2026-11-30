#!/usr/bin/env bash
set -euo pipefail
base=/opt/homelab/dxhunter
[[ $EUID == 0 && $# == 1 ]] || {
  echo "Usage: sudo bash upgrade.sh /path/to/dxhunter.bundle"
  exit 1
}
bundle=$(realpath "$1")
cd "$base/src"
exec 9>"$base/.install.lock"
flock -n 9 || {
  echo "Another installation or upgrade is running"
  exit 1
}
[[ -z "$(git status --porcelain)" ]] || {
  echo "Source tree has local edits. Upgrade stopped."
  exit 1
}
git bundle verify "$bundle"
git fetch "$bundle" refs/heads/main
target=$(git rev-parse FETCH_HEAD)
previous=$(git rev-parse HEAD)
if [[ "$target" == "$previous" ]]; then
  echo "Already at $target"
  exit 0
fi
git merge-base --is-ancestor "$previous" "$target" || {
  echo "Bundle is not a descendant of the installed release"
  exit 1
}
bash backup.sh
git switch --detach "$target"
if ! docker compose up --build -d --wait; then
  git switch --detach "$previous"
  docker compose up --build -d --wait
  echo "Upgrade failed. Previous source restored. The pre-upgrade backup is in $base/backups."
  exit 1
fi
echo "Upgraded DX Hunter to $target"
