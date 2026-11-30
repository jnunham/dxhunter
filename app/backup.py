"""Backup and restore, streamed through stdin/stdout so no host paths are needed.

    docker compose exec -T hunter python -m app.backup > backup.tar.gz
    docker compose run --rm --no-deps -T hunter python -m app.backup --restore < backup.tar.gz

A backup holds a consistent online copy of the SQLite database (settings,
filters, profiles, the last complete Wavelog snapshot, recent spots) and the
secrets folder (encryption key for the stored Wavelog key, TLS certificate,
any legacy password file). Keep it private.
"""

import io
import os
import sqlite3
import sys
import tarfile
import time
from pathlib import Path

DATA = Path(os.environ.get("DXH_DATA", "/data"))


def backup(out):
    tmp = DATA / ".backup.sqlite"
    tmp.unlink(missing_ok=True)
    try:
        dest = sqlite3.connect(tmp)
        src = sqlite3.connect(DATA / "hunter.sqlite")
        src.backup(dest)
        src.close()
        if dest.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise SystemExit("Database integrity check failed")
        dest.close()
        with tarfile.open(fileobj=out, mode="w|gz") as tar:
            tar.add(tmp, arcname="hunter.sqlite")
            secrets = DATA / "secrets"
            if secrets.is_dir():
                for f in sorted(secrets.iterdir()):
                    if f.is_file():
                        tar.add(f, arcname="secrets/" + f.name)
    finally:
        tmp.unlink(missing_ok=True)


def restore(stream):
    blob = io.BytesIO(stream.read())
    with tarfile.open(fileobj=blob, mode="r:gz") as tar:
        members = tar.getmembers()
        names = {m.name for m in members}
        if "hunter.sqlite" not in names:
            raise SystemExit("Not a DX Hunter backup: hunter.sqlite missing")
        for m in members:
            ok = m.isfile() and (
                m.name == "hunter.sqlite"
                or (m.name.startswith("secrets/") and "/" not in m.name[8:])
            )
            if not ok:
                raise SystemExit("Unexpected entry in backup: " + m.name)
        staged = DATA / ".restore.sqlite"
        staged.write_bytes(tar.extractfile("hunter.sqlite").read())
        db = sqlite3.connect(staged)
        good = db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        db.close()
        if not good:
            staged.unlink()
            raise SystemExit("Backup database failed its integrity check")
        secrets = DATA / "secrets"
        secrets.mkdir(mode=0o700, exist_ok=True)
        for m in members:
            if m.name.startswith("secrets/"):
                target = secrets / m.name[8:]
                target.unlink(missing_ok=True)
                fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as f:
                    f.write(tar.extractfile(m).read())
    for suffix in ("-wal", "-shm"):
        (DATA / ("hunter.sqlite" + suffix)).unlink(missing_ok=True)
    os.replace(staged, DATA / "hunter.sqlite")
    print("Restored backup into", DATA, "at", time.strftime("%Y-%m-%d %H:%M:%S"))


if __name__ == "__main__":
    if sys.argv[1:] == ["--restore"]:
        restore(sys.stdin.buffer)
    elif not sys.argv[1:]:
        backup(sys.stdout.buffer)
    else:
        print(__doc__)
        sys.exit(2)
