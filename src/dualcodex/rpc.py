import json
import os
import re
import selectors
import signal
import subprocess
import time
from contextlib import contextmanager, suppress

from . import __version__
from .errors import ProtocolError
from .native import control_socket

MAX_FRAME = 16 * 1024 * 1024


def rpc_error(error):
    message = str(error.get("message", "")).lower()
    code = error.get("code")
    if code == -32601 or "unknown method" in message or "method not found" in message:
        return ProtocolError(
            "This Codex version does not expose the requested App Server method.",
            kind="unsupported",
        )
    if code == 429 or re.search(r"\b429\b|too many requests", message):
        retry = re.search(r"retry[-_ ]after[=: ]+([0-9]{1,6})\b", message)
        return ProtocolError(
            "Codex rate-limited this refresh.",
            kind="rate_limited",
            retry_after=int(retry.group(1)) if retry else None,
        )
    if code in (401, 403) or re.search(
        r"\b(401|403)\b|unauthori[sz]ed|authentication required|token (expired|revoked)",
        message,
    ):
        return ProtocolError("ChatGPT authentication needs attention.", kind="auth")
    if code == -32602:
        return ProtocolError(
            "The requested data is unavailable from this Codex App Server.",
            kind="unavailable",
        )
    return ProtocolError(
        "Codex could not complete the read. Check connectivity and run dualcodex doctor."
    )


class Client:
    def __init__(self, process, timeout):
        self.process = process
        self.timeout = timeout
        self.buffer = bytearray()
        self.seq = 0

    def send(self, message):
        try:
            self.process.stdin.write(
                json.dumps(message, separators=(",", ":")).encode() + b"\n"
            )
            self.process.stdin.flush()
        except (BrokenPipeError, OSError):
            raise ProtocolError("The Codex App Server connection closed.") from None

    def read(self, deadline):
        with selectors.DefaultSelector() as selector:
            selector.register(self.process.stdout, selectors.EVENT_READ)
            while True:
                if time.monotonic() >= deadline:
                    raise ProtocolError("The Codex App Server timed out.")
                end = self.buffer.find(b"\n")
                if end >= 0:
                    line = bytes(self.buffer[:end])
                    del self.buffer[: end + 1]
                    try:
                        message = json.loads(line)
                    except (ValueError, UnicodeError):
                        raise ProtocolError(
                            "Codex returned an invalid App Server message."
                        ) from None
                    if not isinstance(message, dict):
                        raise ProtocolError(
                            "Codex returned an unexpected App Server message."
                        )
                    return message
                if not selector.select(max(0, deadline - time.monotonic())):
                    raise ProtocolError("The Codex App Server timed out.")
                chunk = os.read(self.process.stdout.fileno(), 65536)
                if not chunk:
                    raise ProtocolError("The Codex App Server closed before replying.")
                self.buffer.extend(chunk)
                if len(self.buffer) > MAX_FRAME:
                    raise ProtocolError("The Codex App Server response was too large.")

    def request(self, method, params=None):
        self.seq += 1
        request = {"id": self.seq, "method": method}
        if params is not None:
            request["params"] = params
        self.send(request)
        deadline = time.monotonic() + self.timeout
        while True:
            message = self.read(deadline)
            if "method" in message:
                if "id" in message:
                    self.send(
                        {
                            "id": message["id"],
                            "error": {
                                "code": -32601,
                                "message": "Client does not implement this request",
                            },
                        }
                    )
                continue
            if type(message.get("id")) is not int or message["id"] != self.seq:
                continue
            if isinstance(message.get("error"), dict):
                raise rpc_error(message["error"])
            if not isinstance(message.get("result"), dict):
                raise ProtocolError("Codex returned an unexpected App Server result.")
            return message["result"]

    def initialize(self):
        self.request(
            "initialize",
            {
                "clientInfo": {
                    "name": "dualcodex",
                    "title": "DualCodex",
                    "version": __version__,
                }
            },
        )
        self.send({"method": "initialized"})


@contextmanager
def connection(native, home, *, timeout=18, proxy=False):
    args = ["app-server", "proxy"] if proxy else ["app-server", "--listen", "stdio://"]
    try:
        process = subprocess.Popen(
            [native.binary(), *args],
            cwd=native.store.work,
            env=native.env(home),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        raise ProtocolError("Could not start the native Codex App Server.") from None
    try:
        client = Client(process, timeout)
        client.initialize()
        yield client
    finally:
        with suppress(OSError):
            process.stdin.close()
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
        finally:
            process.stdout.close()


@contextmanager
def profile_connection(native, profile, *, timeout=18):
    home = native.store.home(profile)
    # Reuse a running native daemon when present. Never start a second auth manager beside it.
    # A stale socket is handled by Codex; display the connection error if it still exists.
    with connection(
        native, home, timeout=timeout, proxy=control_socket(home).is_socket()
    ) as client:
        yield client


def read_account(client):
    result = client.request("account/read", {"refreshToken": False})
    account = result.get("account")
    if not isinstance(account, dict) or account.get("type") != "chatgpt":
        raise ProtocolError("A managed ChatGPT sign-in is required.", kind="auth")
    return account, result.get("userId")
