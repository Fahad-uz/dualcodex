import hashlib
import os
import secrets
import shutil
import sqlite3
import stat
import tempfile
from pathlib import Path

from .errors import DualCodexError, ProtocolError
from .rpc import profile_connection, read_account
from .storage import Profile, account_name, sync_directory

TEMPLATE_ITEMS = (
    "AGENTS.md",
    "AGENTS.override.md",
    "agents",
    "hooks.json",
    "rules",
    "skills",
    "themes",
    "prompts",
    "permissions",
    "plugins/cache",
)
ISOLATED_PATHS = ("sqlite_home", "log_dir")
OPENAI_ENDPOINTS = {
    "chatgpt_base_url": "https://chatgpt.com/backend-api",
    "openai_base_url": "https://api.openai.com/v1",
}
SKIPPED_NAMES = {".git", ".credentials.json", "auth.json", ".env", ".oauth"}
READY_MARKER = ".dualcodex-prepared"


def copy_asset(source, target):
    try:
        mode = source.lstat().st_mode
    except FileNotFoundError:
        return
    if source.name in SKIPPED_NAMES:
        return
    if stat.S_ISDIR(mode):
        target.mkdir(mode=0o700, parents=True, exist_ok=True)
        for entry in source.iterdir():
            copy_asset(entry, target / entry.name)
    elif stat.S_ISREG(mode):
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        shutil.copyfile(source, target, follow_symlinks=False)
        if target.is_symlink():
            target.unlink()
        else:
            target.chmod(0o700 if mode & stat.S_IXUSR else 0o600)


def native_config(path, target, backend, template, home):
    import tomlkit
    from tomlkit.exceptions import ParseError

    try:
        data = (
            tomlkit.parse(path.read_text(encoding="utf-8"))
            if path
            else tomlkit.document()
        )
    except (UnicodeError, ParseError):
        raise DualCodexError(
            f"Cannot copy the native configuration at {path}. Correct it or use --clean."
        ) from None

    for key in ISOLATED_PATHS:
        data.pop(key, None)
    for key, expected in OPENAI_ENDPOINTS.items():
        if key in data and str(data[key]).rstrip("/") != expected:
            raise DualCodexError(
                f"The template sets {key}. Use a template with official account endpoints or use --clean."
            )
    data["cli_auth_credentials_store"] = backend

    if template:
        old = str(template) + os.sep
        new = str(home) + os.sep

        def rebase_config_paths(container):
            if isinstance(container, dict):
                values = container.items()
            elif isinstance(container, list):
                values = enumerate(container)
            else:
                return
            for key, value in list(values):
                if isinstance(value, str) and value.startswith(old):
                    suffix = value.removeprefix(old)
                    if any(
                        suffix == item or suffix.startswith(item + "/")
                        for item in TEMPLATE_ITEMS
                    ):
                        container[key] = new + suffix
                else:
                    rebase_config_paths(value)

        rebase_config_paths(data)
    target.write_text(tomlkit.dumps(data), encoding="utf-8")
    target.chmod(0o600)


def prepare(home, backend, template):
    if (home / READY_MARKER).is_file():
        return
    if template:
        template = template.expanduser().resolve()
        if not template.is_dir():
            raise DualCodexError(
                f"Native configuration template is missing at {template}."
            )
        if (
            home == template
            or home.is_relative_to(template)
            or template.is_relative_to(home)
        ):
            raise DualCodexError(
                "Choose a template outside the managed profile directory."
            )
    with tempfile.TemporaryDirectory(prefix=".prepare-", dir=home) as tmp:
        staging = Path(tmp)
        sources = {}
        if template:
            for item in TEMPLATE_ITEMS:
                source = template / item
                if source.resolve().is_relative_to(template):
                    copy_asset(source, staging / item)
            for source in (template / "config.toml", *template.glob("*.config.toml")):
                if source.is_file() and not source.is_symlink():
                    sources[source.name] = source
        for name in sorted(sources.keys() | {"config.toml"}):
            native_config(sources.get(name), staging / name, backend, template, home)
        for item in staging.iterdir():
            destination = home / item.name
            if destination.is_dir() and not destination.is_symlink():
                # A previous interrupted preparation may have finished copying this item.
                continue
            os.replace(item, destination)
        fd = os.open(
            home / READY_MARKER, os.O_CREAT | os.O_NOFOLLOW | os.O_WRONLY, 0o600
        )
        os.close(fd)
        sync_directory(home)


def identity_hash(value, *, email=False):
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip().casefold() if email else value.strip()
    return hashlib.sha256(value.encode()).hexdigest()


def identity(account, user_id):
    return identity_hash(user_id), identity_hash(account.get("email"), email=True)


def same_identity(profile, user_hash, email_hash):
    if profile.user_hash and user_hash:
        return profile.user_hash == user_hash
    return bool(profile.email_hash and email_hash and profile.email_hash == email_hash)


def verified_account(client, profile):
    account, user_id = read_account(client)
    if not same_identity(profile, *identity(account, user_id)):
        raise ProtocolError(
            f"The stored sign-in does not match {profile.name}. Reconnect its original account.",
            kind="auth",
        )
    return account


class Accounts:
    def __init__(self, store, native):
        self.store = store
        self.native = native

    def add(self, name, backend, template, *, device=False):
        account_name(name)
        self.native.version()
        profile_id = secrets.token_hex(8)
        try:
            with self.store.transaction(write=True) as db:
                db.execute(
                    "INSERT INTO profiles VALUES (?, ?, ?, 'creating', NULL, NULL)",
                    (profile_id, name, backend),
                )
        except sqlite3.IntegrityError:
            raise DualCodexError(
                f"{name!r} is already registered. Run dualcodex login {name!r} to retry."
            ) from None
        profile = self.store.get(profile_id)
        self.login(profile, template, device=device)

    def login(self, profile, template, *, device=False, verify=False):
        with self.native.lock(profile, exclusive=True, create=True) as (current, _):
            if current.state not in ("creating", "ready", "reauth"):
                raise DualCodexError(
                    "This account cannot be signed in while it is being removed."
                )
            prepare(self.store.home(current), current.backend, template)
            with self.store.transaction(write=True) as db:
                db.execute(
                    "UPDATE profiles SET state = 'reauth' WHERE id = ?", (current.id,)
                )
            if not verify:
                self.native.stop_daemon(current)
                args = ["login", "--device-auth"] if device else ["login"]
                print(
                    f"Sign in to {current.name} using the official Codex login.",
                    flush=True,
                )
                if self.native.command(current, args) != 0:
                    raise DualCodexError(
                        f"Native sign-in failed. Retry with dualcodex login {current.name!r}."
                    )
            try:
                with profile_connection(self.native, current) as client:
                    account, user_id = read_account(client)
                user_hash, email_hash = identity(account, user_id)
                if not user_hash and not email_hash:
                    raise DualCodexError("Codex did not return an account identity.")
                if (current.user_hash or current.email_hash) and not same_identity(
                    current, user_hash, email_hash
                ):
                    raise DualCodexError(
                        f"This profile belongs to a different ChatGPT account. Sign in to the original account for {current.name}."
                    )
            except DualCodexError as error:
                raise DualCodexError(
                    f"{error} To recheck a completed sign-in, run dualcodex login {current.name!r} --verify."
                ) from None
            with self.store.transaction(write=True) as db:
                peers = db.execute(
                    "SELECT * FROM profiles WHERE id <> ? AND state <> 'removed'",
                    (current.id,),
                )
                for row in peers:
                    other = Profile.from_row(row)
                    if same_identity(other, user_hash, email_hash):
                        raise DualCodexError(
                            f"This ChatGPT identity is already registered as {other.name}. "
                            f"Run dualcodex login {current.name!r} and choose a different identity."
                        )
                db.execute(
                    """UPDATE profiles SET state = 'ready', user_hash = COALESCE(?, user_hash),
                       email_hash = COALESCE(?, email_hash) WHERE id = ?""",
                    (user_hash, email_hash, current.id),
                )
                db.execute("DELETE FROM usage WHERE profile = ?", (current.id,))
                plan = account.get("planType")
                db.execute(
                    "INSERT INTO usage VALUES (?, NULL, NULL, 0, 0, NULL, 'connected', ?)",
                    (current.id, plan[:150] if isinstance(plan, str) else None),
                )
        print(f"Connected {current.name}.")

    def switch(self, name):
        profile = self.store.find(name)
        with self.store.transaction(write=True) as db:
            row = db.execute(
                "SELECT name, state FROM profiles WHERE id = ?", (profile.id,)
            ).fetchone()
            if row["state"] != "ready":
                raise DualCodexError(f"Connect {row['name']} before selecting it.")
            db.execute("UPDATE settings SET active = ?", (profile.id,))
        print(f"Active account set to {row['name']}.")

    def rename(self, name, new_name):
        account_name(new_name)
        profile = self.store.find(name)
        try:
            with self.store.transaction(write=True) as db:
                changed = db.execute(
                    "UPDATE profiles SET name = ? WHERE id = ? AND state NOT IN ('removed','removing')",
                    (new_name, profile.id),
                ).rowcount
                if not changed:
                    raise DualCodexError(
                        "This account is being removed or was already removed."
                    )
        except sqlite3.IntegrityError:
            raise DualCodexError(f"{new_name!r} is already registered.") from None
        print(f"Renamed {name} to {new_name}.")

    def remove(self, profile, *, clear_active):
        with self.native.lock(profile, exclusive=True, create=True) as (current, _):
            with self.store.transaction(write=True) as db:
                active = db.execute("SELECT active FROM settings").fetchone()[0]
                if current.id == active and not clear_active:
                    raise DualCodexError(
                        "Switch accounts first or supply --clear-active to clear selection explicitly."
                    )
                if current.state == "removed":
                    raise DualCodexError("This account was already removed.")
                db.execute(
                    "UPDATE profiles SET state = 'removing' WHERE id = ?", (current.id,)
                )
            home = self.store.home(current)
            if (home / READY_MARKER).exists():
                self.native.stop_daemon(current)
                if self.native.command(current, ["logout"]) != 0:
                    raise DualCodexError(
                        f"Native sign-out failed. Retry dualcodex remove {current.name!r}."
                    )
            with self.store.transaction(write=True) as db:
                db.execute(
                    "UPDATE settings SET active = NULL WHERE active = ?", (current.id,)
                )
                db.execute("DELETE FROM usage WHERE profile = ?", (current.id,))
                db.execute(
                    "UPDATE profiles SET state = 'removed' WHERE id = ?", (current.id,)
                )
        print(
            f"Removed {current.name}. Its signed-out Codex home and session files are at {home}"
        )
