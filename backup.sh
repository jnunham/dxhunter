#!/usr/bin/env bash
# Writes backups/dxhunter-<UTC time>.tar.gz (database + secrets). Keep it private.
source "$(dirname "$0")/lib.sh"
umask 077
running || { echo "DX Hunter is not running. Start it with: ./install.sh"; exit 1; }
mkdir -p backups
file="backups/dxhunter-$(date -u +%Y%m%dT%H%M%SZ).tar.gz"
compose exec -T hunter python -m app.backup >"$file.part"
mv "$file.part" "$file"
echo "$PWD/$file"
