import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings
from django.core.management.base import CommandError
from django.db import connection


def backup_database():
    if connection.vendor != "sqlite":
        raise CommandError("Automatic backups require the project's SQLite database.")
    source = Path(connection.settings_dict["NAME"]).resolve()
    if not source.is_file():
        raise CommandError("The SQLite database file does not exist.")

    folder = settings.BASE_DIR / "backups"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    target = folder / f"{source.stem}-{stamp}.sqlite3"
    folder.mkdir(exist_ok=True)
    with target.open("xb"):
        pass
    try:
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original:
            with closing(sqlite3.connect(target)) as copy:
                original.backup(copy)
                if copy.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                    raise CommandError("The SQLite backup failed its integrity check.")
    except Exception:
        target.unlink()
        raise
    return target
