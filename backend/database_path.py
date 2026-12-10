"""Stable SQLite path resolution and safe import of legacy project data."""

from datetime import datetime
from contextlib import closing
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import threading


DATABASE_PATH_ENV = "FOCUSAI_DATABASE_PATH"
DATABASE_FILENAME = "focusai.db"

_migration_lock = threading.Lock()


class DatabaseMigrationError(RuntimeError):
    """Raised when existing data cannot be selected or copied safely."""


def app_data_directory():
    """Return a stable per-user application-data directory."""
    if os.name == "nt":
        root = os.environ.get("LOCALAPPDATA") or (
            Path.home() / "AppData" / "Local"
        )
    else:
        root = os.environ.get("XDG_DATA_HOME") or (
            Path.home() / ".local" / "share"
        )
    return Path(root).expanduser() / "FocusAI"


def legacy_database_candidates():
    """Return only the two known locations used by the old relative path."""
    backend_directory = Path(__file__).resolve().parent
    project_directory = backend_directory.parent
    return [
        backend_directory / DATABASE_FILENAME,
        project_directory / DATABASE_FILENAME,
    ]


def database_path_without_migration():
    """Return the configured database destination without creating or migrating it."""
    override = os.environ.get(DATABASE_PATH_ENV)
    if override:
        return Path(override).expanduser().resolve()
    return (app_data_directory() / DATABASE_FILENAME).resolve()


def _legacy_record_count(path):
    """Return the app-record count for a valid legacy DB, or zero if empty."""
    path = Path(path)
    if not path.exists() or path.stat().st_size == 0:
        return 0

    try:
        uri = path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as connection:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()
            if not integrity or integrity[0] != "ok":
                raise DatabaseMigrationError(
                    f"Legacy database failed integrity check: {path}"
                )
            tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            count = 0
            for table in ("activity_log", "user_sessions"):
                if table in tables:
                    count += int(
                        connection.execute(
                            f'SELECT COUNT(*) FROM "{table}"'
                        ).fetchone()[0]
                    )
            return count
    except DatabaseMigrationError:
        raise
    except sqlite3.Error as error:
        raise DatabaseMigrationError(
            f"Could not safely inspect legacy database: {path}"
        ) from error


def _create_verified_backup(source):
    """Create a consistent SQLite backup without changing the source file."""
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup_path = source.with_name(
        f"{source.stem}.phase12-backup-{timestamp}{source.suffix}"
    )
    suffix = 1
    while True:
        try:
            descriptor = os.open(
                backup_path,
                os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                0o600,
            )
            os.close(descriptor)
            break
        except FileExistsError:
            backup_path = source.with_name(
                f"{source.stem}.phase12-backup-{timestamp}-{suffix}{source.suffix}"
            )
            suffix += 1
    source_uri = source.resolve().as_uri() + "?mode=ro"

    try:
        with closing(sqlite3.connect(source_uri, uri=True)) as source_connection:
            with closing(sqlite3.connect(str(backup_path))) as backup_connection:
                source_connection.backup(backup_connection)
                backup_connection.commit()
                result = backup_connection.execute(
                    "PRAGMA integrity_check"
                ).fetchone()
                if not result or result[0] != "ok":
                    raise DatabaseMigrationError(
                        "The legacy database backup did not pass integrity check."
                    )
    except Exception:
        backup_path.unlink(missing_ok=True)
        raise
    return backup_path


def _copy_without_overwrite(source, destination):
    """Copy a prepared DB into place atomically, refusing an existing target."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=destination.parent,
            prefix=f".{destination.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
        shutil.copy2(source, temporary_path)
        # A hard-link is atomic and fails if another process created the
        # destination in the meantime. The temporary file is on the same volume.
        os.link(temporary_path, destination)
    except FileExistsError:
        return False
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return True


def resolve_database_path():
    """Resolve the DB path and safely import the one populated legacy DB.

    FOCUSAI_DATABASE_PATH is an explicit destination override. It never imports
    project data, which keeps test and development databases isolated.
    """
    override = os.environ.get(DATABASE_PATH_ENV)
    if override:
        path = database_path_without_migration()
        if path.exists() and path.is_dir():
            raise IsADirectoryError(f"{DATABASE_PATH_ENV} must name a database file")
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    destination = (app_data_directory() / DATABASE_FILENAME).resolve()
    with _migration_lock:
        if destination.exists():
            return destination

        populated = []
        for candidate in legacy_database_candidates():
            candidate = Path(candidate).resolve()
            if candidate == destination or not candidate.exists():
                continue
            record_count = _legacy_record_count(candidate)
            if record_count:
                populated.append(candidate)

        if len(populated) > 1:
            raise DatabaseMigrationError(
                "More than one legacy FocusAI database contains records; "
                "automatic migration was stopped to avoid choosing the wrong data."
            )

        if populated:
            source = populated[0]
            backup_path = _create_verified_backup(source)
            destination.parent.mkdir(parents=True, exist_ok=True)
            copied = _copy_without_overwrite(backup_path, destination)
            if not copied and not destination.exists():
                raise DatabaseMigrationError(
                    "Could not install the verified database copy safely."
                )
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)

    return destination
