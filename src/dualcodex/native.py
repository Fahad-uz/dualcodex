import errno
import fcntl
import os
import re
import shutil
import subprocess
import sys
from contextlib import contextmanager

from .errors import BusyError, DualCodexError
from .storage import private_directory

# These variables can select a different identity, credential authority, or state DB.
ACCOUNT_ENV = {
    "OPENAI_API_KEY",
    "CODEX_API_KEY",
    "CODEX_ACCESS_TOKEN",
    "CODEX_SQLITE_HOME",
    "OPENAI_WORKLOAD_IDENTITY_CONTEXT",
    "OPENAI_IDENTITY_TOKEN_FILE",
    "OPENAI_IDENTITY_TOKEN_SOURCE",
    "OPENAI_SPIFFE_AUDIENCE",
    "OPENAI_SPIFFE_ID",
    "OPENAI_BASE_URL",
    "CODEX_REFRESH_TOKEN_URL_OVERRIDE",
    "CODEX_REVOKE_TOKEN_URL_OVERRIDE",
    "CODEX_APP_SERVER_LOGIN_CLIENT_ID",
    "CODEX_AGENT_IDENTITY_AUTHAPI_BASE_URL",
    "CODEX_AGENT_IDENTITY_JWKS_BASE_URL",
    "CODEX_INTERNAL_ORIGINATOR_OVERRIDE",
    "CODEX_APP_TOOLS_PIPE_PATH",
    "CODEX_SESSION_ID",
    "CODEX_THREAD_ID",
    "CODEX_TOOL_CALL_ID",
}
VERSION = re.compile(r"^codex-cli (\d+)\.(\d+)\.(\d+)([^\s]*)$")
KNOWN_VERSION = (0, 174, 0)


class Native:
    def __init__(self, store, *, launch_umask=None):
        self.store = store
        self.launch_umask = launch_umask

    def binary(self):
        configured = self.store.settings()["codex_path"]
        binary = shutil.which(configured or "codex")
        if not binary:
            raise DualCodexError(
                "The official Codex CLI is unavailable. Install it or set dualcodex config --codex PATH."
            )
        return os.path.abspath(binary)

    def version(self):
        try:
            process = subprocess.run(
                [self.binary(), "--version"],
                cwd=self.store.work,
                env=self.env(self.store.work),
                capture_output=True,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise DualCodexError("Could not obtain the native Codex version.") from None
        response = process.stdout.decode("utf-8", errors="replace").strip()
        match = VERSION.fullmatch(response) if process.returncode == 0 else None
        if match is None:
            raise DualCodexError(
                "The configured executable did not report a Codex CLI version."
            )
        return response, tuple(int(n) for n in match.groups()[:3])

    def env(self, home):
        environment = {
            key: value for key, value in os.environ.items() if key not in ACCOUNT_ENV
        }
        environment["CODEX_HOME"] = str(home)
        return environment

    @contextmanager
    def lock(self, profile, *, exclusive, ready=False, create=False):
        home = self.store.home(profile)
        if create:
            private_directory(home)
        else:
            if not home.is_dir():
                raise DualCodexError(f"The Codex home for {profile.name} is missing.")
            private_directory(home)
        fd = os.open(
            home / ".dualcodex.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600
        )
        try:
            mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
            try:
                fcntl.flock(fd, mode | fcntl.LOCK_NB)
            except OSError as error:
                if error.errno not in (errno.EAGAIN, errno.EACCES):
                    raise
                raise BusyError(
                    f"{profile.name} is in use by another DualCodex process."
                ) from None
            current = self.store.get(profile.id)
            if ready and current.state != "ready":
                raise DualCodexError(
                    f"Run dualcodex login {current.name!r} to finish connecting this account."
                )
            yield current, fd
        finally:
            os.close(fd)

    def command(self, profile, args, *, cwd=None):
        return subprocess.run(
            [self.binary(), *args],
            cwd=cwd or self.store.work,
            env=self.env(self.store.home(profile)),
            check=False,
        ).returncode

    def stop_daemon(self, profile):
        socket = control_socket(self.store.home(profile))
        if (
            socket.is_socket()
            and self.command(profile, ["app-server", "daemon", "stop"]) != 0
        ):
            raise DualCodexError(
                f"Could not stop the native app-server daemon for {profile.name}."
            )

    def auth_status(self, profile):
        try:
            result = subprocess.run(
                [self.binary(), "login", "status"],
                cwd=self.store.work,
                env=self.env(self.store.home(profile)),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=6,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired, DualCodexError):
            return "unknown"
        if result.returncode == 0 and b"Logged in using ChatGPT" in result.stdout:
            return "connected"
        if result.returncode == 1 and b"Not logged in" in result.stdout:
            return "signed_out"
        return "unknown"

    def launch(self, profile, args, *, cwd=None, action=None):
        from .accounts import verified_account
        from .rpc import profile_connection

        with self.lock(profile, exclusive=False, ready=True) as (current, fd):
            with profile_connection(self, current) as client:
                verified_account(client, current)
            executable = self.binary()
            if cwd is not None:
                os.chdir(cwd)
            if action:
                print(
                    f"{action}  ·  Account {current.name}", file=sys.stderr, flush=True
                )
            # A shared lease follows the native launcher for the lifetime of its terminal process.
            os.set_inheritable(fd, True)
            if self.launch_umask is not None:
                os.umask(self.launch_umask)
            os.execve(
                executable, [executable, *args], self.env(self.store.home(current))
            )


def control_socket(home):
    return home / "app-server-control/app-server-control.sock"
