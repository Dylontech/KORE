"""Private SQLite files shared by the chat history and the assistant."""
import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path


def data_path(name: str) -> Path:
    base = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share")
    return base / "kore" / name


@contextmanager
def private_database(path: Path, schema: str):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.parent.is_symlink() or path.is_symlink():
        raise OSError("unsafe database path")
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        os.fchmod(fd, 0o600)
    finally:
        os.close(fd)
    with closing(sqlite3.connect(path, timeout=2)) as db, db:
        db.row_factory = sqlite3.Row
        db.executescript("PRAGMA foreign_keys=ON; PRAGMA secure_delete=ON;" + schema)
        yield db
