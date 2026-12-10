import json
import os
import re
import sqlite3
import stat
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .errors import DualCodexError

SCHEMA_VERSION = 1
NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,47}\Z")
PROFILE_PATTERN = re.compile(r"[0-9a-f]{16}\Z")


def data_root():
    value = os.environ.get("DUALCODEX_HOME")
    return Path(value).expanduser().absolute() if value else Path.home() / ".dualcodex"


def private_directory(path):
    path.mkdir(parents=True, mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise DualCodexError(f"Expected a private directory you own at {path}")
    if stat.S_IMODE(info.st_mode) & 0o077:
        raise DualCodexError(f"Restrict directory permissions to 0700 at {path}")


def verify_private_file(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
        raise DualCodexError(f"Expected a regular file you own at {path}")
    if stat.S_IMODE(info.st_mode) & 0o077:
        raise DualCodexError(f"Restrict file permissions to 0600 at {path}")


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_new(path, populate):
    """Publish a private, fully written file without replacing an existing file."""
    fd, temporary = tempfile.mkstemp(prefix=".dualcodex-", dir=path.parent)
    tmp = Path(temporary)
    try:
        os.close(fd)
        populate(tmp)
        with tmp.open("rb") as stream:
            os.fsync(stream.fileno())
        try:
            os.link(tmp, path)
        except FileExistsError:
            raise DualCodexError(f"File already exists at {path}") from None
        sync_directory(path.parent)
    finally:
        tmp.unlink(missing_ok=True)


def write_json(path, value):
    write_new(
        path,
        lambda tmp: tmp.write_text(
            json.dumps(value, ensure_ascii=True, indent=2) + "\n", encoding="utf-8"
        ),
    )


def account_name(value):
    if (
        not isinstance(value, str)
        or value != value.strip()
        or not NAME_PATTERN.fullmatch(value)
    ):
        raise DualCodexError(
            "Use an account name of 1–48 characters with letters, digits, spaces, _, . or -."
        )
    return value


@dataclass(frozen=True)
class Profile:
    id: str
    name: str
    backend: str
    state: str
    user_hash: str | None
    email_hash: str | None

    @classmethod
    def from_row(cls, row):
        if not PROFILE_PATTERN.fullmatch(row["id"]):
            raise DualCodexError("The account database contains an invalid profile ID.")
        return cls(**dict(row))


class Store:
    def __init__(self, root):
        self.root = root
        self.path = root / "state.sqlite3"
        self.profiles_root = root / "profiles"
        self.work = root / "service"
        self.backups = root / "backups"
        self.checkpoints = root / "checkpoints"
        for path in (
            self.root,
            self.profiles_root,
            self.work,
            self.backups,
            self.checkpoints,
        ):
            private_directory(path)
        self._create_database()

    def _create_database(self):
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        os.close(fd)
        verify_private_file(self.path)
        with self.transaction() as db:
            current = db.execute("PRAGMA user_version").fetchone()[0]
        if current == SCHEMA_VERSION:
            self._enable_wal()
            return
        with self.transaction(write=True) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                for sql in (
                    """CREATE TABLE profiles (
                        id TEXT PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE,
                        backend TEXT NOT NULL CHECK (backend IN ('keyring','file')),
                        state TEXT NOT NULL CHECK (state IN ('creating','ready','reauth','removing','removed')),
                        user_hash TEXT, email_hash TEXT
                    )""",
                    """CREATE UNIQUE INDEX registered_profile_name ON profiles (name)
                       WHERE state <> 'removed'""",
                    """CREATE TABLE settings (
                        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                        active TEXT REFERENCES profiles (id),
                        codex_path TEXT, interval INTEGER NOT NULL DEFAULT 300,
                        stale_after INTEGER NOT NULL DEFAULT 900
                    )""",
                    "INSERT INTO settings (singleton) VALUES (1)",
                    """CREATE TABLE usage (
                        profile TEXT PRIMARY KEY REFERENCES profiles (id),
                        snapshot TEXT, fetched_at REAL, attempted_at REAL NOT NULL,
                        retry_at REAL NOT NULL, problem TEXT, auth_status TEXT NOT NULL, plan TEXT
                    )""",
                    "PRAGMA user_version = 1",
                ):
                    db.execute(sql)
            elif version != SCHEMA_VERSION:
                raise DualCodexError(
                    f"Database schema {version} requires a compatible DualCodex version."
                )
        self._enable_wal()

    def _enable_wal(self):
        db = self._open()
        try:
            if db.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
                db.execute("PRAGMA journal_mode = WAL")
        finally:
            db.close()

    def _open(self):
        db = sqlite3.connect(self.path, timeout=8, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    @contextmanager
    def transaction(self, *, write=False):
        db = self._open()
        try:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def settings(self):
        with self.transaction() as db:
            return dict(db.execute("SELECT * FROM settings").fetchone())

    def inventory(self, *, include_removed=False):
        with self.transaction() as db:
            active = db.execute("SELECT active FROM settings").fetchone()[0]
            query = "SELECT * FROM profiles"
            if not include_removed:
                query += " WHERE state <> 'removed'"
            query += " ORDER BY name COLLATE NOCASE, id"
            entries = [Profile.from_row(row) for row in db.execute(query)]
        return active, entries

    def find(self, name):
        with self.transaction() as db:
            row = db.execute(
                "SELECT * FROM profiles WHERE name = ? AND state <> 'removed'", (name,)
            ).fetchone()
        if row is None:
            raise DualCodexError(
                f"No registered account named {name!r}. Run dualcodex accounts."
            )
        return Profile.from_row(row)

    def get(self, profile_id):
        with self.transaction() as db:
            row = db.execute(
                "SELECT * FROM profiles WHERE id = ?", (profile_id,)
            ).fetchone()
        if row is None:
            raise DualCodexError("The account record is unavailable.")
        return Profile.from_row(row)

    def selected(self):
        active = self.settings()["active"]
        if active is None:
            raise DualCodexError(
                "Select an account with dualcodex switch NAME. Run dualcodex setup to begin."
            )
        return self.get(active)

    def home(self, profile):
        return self.profiles_root / profile.id

    def backup(self, path):
        def populate(tmp):
            source = self._open()
            target = sqlite3.connect(tmp)
            try:
                source.backup(target)
            finally:
                target.close()
                source.close()

        write_new(path, populate)

    def usage_rows(self):
        with self.transaction() as db:
            return {
                row["profile"]: dict(row) for row in db.execute("SELECT * FROM usage")
            }
