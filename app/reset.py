"""Recovery helpers, run inside the container:

    docker compose exec hunter python -m app.reset --password
    docker compose exec hunter python -m app.reset --wavelog-key

--password     forgets the web login; the next browser visit opens the setup
               wizard (current settings are kept and pre-filled).
--wavelog-key  forgets the stored Wavelog API key (use after losing
               secrets/encryption.key); re-enter it in the wizard.
"""

import os
import sqlite3
import sys
from pathlib import Path


def main(argv):
    if not argv or set(argv) - {"--password", "--wavelog-key"}:
        print(__doc__)
        return 2
    data = Path(os.environ.get("DXH_DATA", "/data"))
    db = sqlite3.connect(data / "hunter.sqlite")
    with db:
        if "--password" in argv:
            db.execute("DELETE FROM state WHERE name IN ('auth','setup_complete')")
            legacy = data / "secrets" / "admin.password"
            if legacy.exists():
                legacy.rename(legacy.with_suffix(".password.old"))
            print("Web login cleared. Open DX Hunter in a browser to run setup.")
        if "--wavelog-key" in argv:
            db.execute("DELETE FROM state WHERE name='credential'")
            print("Stored Wavelog key removed.")
    db.close()
    print("Restart to apply: docker compose restart hunter")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
