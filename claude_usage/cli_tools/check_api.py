"""``task check-api``: poll the backup source once and print the limit windows, never the token."""

import sys
from datetime import UTC, datetime

from claude_usage import limits_api, paths, store
from claude_usage.log import configure_logging


def main() -> None:
    """Poll once against the real profile. Exits 1 if the backup source failed."""
    configure_logging()
    conn = store.connect()
    try:
        snaps = limits_api.poll(conn, paths.credentials_path(), datetime.now(UTC), fetch=limits_api.fetch_usage)
        if not snaps:
            print(f"Backup source failed: {store.get_api_status(conn).last_error}")
            sys.exit(1)
        for snap in snaps:
            resets = "no reset time" if snap.resets_at is None else f"resets {snap.resets_at:%Y-%m-%d %H:%M} UTC"
            print(f"{snap.window}  {snap.used_pct:.1f}%  {resets}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
