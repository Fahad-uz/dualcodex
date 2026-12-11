import hashlib
import os
import secrets
import sqlite3
import tomllib

from .errors import DualCodexError, ProtocolError
from .rpc import profile_connection, read_account
from .storage import Profile, account_name, sync_directory, verify_private_file, write_new

READY_MARKER = ".dualcodex-prepared"
TEMPLATE_TUI_OPTIONS = ("animations", "show_tooltips")


def template_preferences(path):
    from .continuity import read_text

    config = path.expanduser() / "config.toml"
    if config.is_symlink() or not config.is_file():
        raise DualCodexError("Choose a template directory with a regular config.toml.")
    try:
        tui = tomllib.loads(read_text(config, 192 * 1024)).get("tui", {})
    except tomllib.TOMLDecodeError:
        raise DualCodexError("The template contains invalid TOML.") from None
    if not isinstance(tui, dict):
        return {}
    return {
        option: tui[option]
        for option in TEMPLATE_TUI_OPTIONS
        if type(tui.get(option)) is bool
    }


def prepare(home, backend, preferences):
    marker = home / READY_MARKER
    if marker.is_file():
        return
    config = home / "config.toml"
    lines = [
        f'cli_auth_credentials_store = "{backend}"',
        'forced_login_method = "chatgpt"',
    ]
    if preferences:
        lines.extend(("", "[tui]"))
        lines.extend(f"{key} = {str(value).lower()}" for key, value in preferences.items())
    contents = "\n".join(lines) + "\n"
    if config.exists():
        verify_private_file(config)
        if config.read_bytes() != contents.encode():
            raise DualCodexError(
                "This unfinished profile has an existing configuration. Retire it and create a clean profile."
            )
    else:
        write_new(config, lambda temporary: temporary.write_text(contents, encoding="utf-8"))
    fd = os.open(marker, os.O_CREAT | os.O_NOFOLLOW | os.O_WRONLY, 0o600)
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
    user_hash, email_hash = identity(account, user_id)
    if (profile.user_hash and not user_hash) or not same_identity(
        profile, user_hash, email_hash
    ):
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
