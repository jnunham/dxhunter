#!/usr/bin/env bash
# Usage: ./restore.sh backups/dxhunter-....tar.gz
# Replaces the current database and secrets with the backup's copy.
source "$(dirname "$0")/lib.sh"
[[ $# == 1 && -f $1 ]] || { echo "Usage: ./restore.sh path/to/dxhunter-backup.tar.gz"; exit 1; }
archive=$(realpath "$1")
read -rp "Replace the current DX Hunter data with $archive? [y/N] " a
[[ $a =~ ^[Yy] ]] || exit 1
if running; then
  echo "Saving a safety backup of the current data first…"
  bash ./backup.sh
fi
compose build -q
compose stop hunter || true
compose run --rm --no-deps -T hunter python -m app.backup --restore <"$archive"
compose up -d --wait
echo "Restore complete."
