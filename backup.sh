#!/usr/bin/env bash
set -euo pipefail
umask 077
base=/opt/homelab/dxhunter
[[ $EUID == 0 ]] || {
  echo "Run with sudo"
  exit 1
}
cd "$base/src"
exec 9>"$base/.backup.lock"
flock -n 9 || {
  echo "Backup in progress"
  exit 1
}
install -d -m 0700 "$base/backups"
tmp=$(mktemp -d "$base/backups/.staging.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
# The SQLite online backup API includes committed WAL pages.
docker compose exec -T hunter python -c "import sqlite3,sys,tempfile,pathlib; t=tempfile.NamedTemporaryFile(dir='/tmp'); d=sqlite3.connect(t.name); sqlite3.connect('/data/hunter.sqlite').backup(d); assert d.execute('pragma integrity_check').fetchone()==('ok',); d.close(); sys.stdout.buffer.write(pathlib.Path(t.name).read_bytes())" >"$tmp/hunter.sqlite"
cp -a "$base/secrets" "$tmp/secrets"
git bundle create "$tmp/source.bundle" HEAD
file="$base/backups/dxhunter-$(date -u +%Y%m%dT%H%M%SZ)-$$.tar.gz"
tar -C "$tmp" -czf "$tmp/backup.tar.gz" hunter.sqlite secrets source.bundle
mv "$tmp/backup.tar.gz" "$file"
echo "$file"
