"""Run against the installed Codex binary with temporary homes and loopback fixtures."""

import errno
import fcntl
import json
import os
import pty
import select
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from dualcodex.accounts import prepare
from dualcodex.continuity import list_threads, read_thread
from dualcodex.errors import ProtocolError
from dualcodex.native import Native
from dualcodex.rpc import connection
from dualcodex.storage import Store


class ResponsesFixture(BaseHTTPRequestHandler):
    def log_message(self, _format, *_args):
        pass

    def do_POST(self):
        if self.path != "/v1/responses":
            self.send_error(404)
            return
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.inputs.append(body["input"])
        index = len(self.server.inputs)
        response = {"id": f"resp_fixture_{index}"}
        item = {
            "id": f"msg_fixture_{index}",
            "type": "message",
            "role": "assistant",
            "content": [
                {
                    "type": "output_text",
                    "text": "Native fixture reply.",
                    "annotations": [],
                }
            ],
        }
        events = [
            ("response.created", {"response": {**response, "output": []}}),
            ("response.output_item.done", {"item": item}),
            (
                "response.completed",
                {
                    "response": {
                        **response,
                        "usage": {
                            "input_tokens": 1,
                            "output_tokens": 1,
                            "total_tokens": 2,
                        },
                    }
                },
            ),
        ]
        payload = "".join(
            f"event: {name}\ndata: {json.dumps({'type': name, **fields})}\n\n"
            for name, fields in events
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


@contextmanager
def responses_fixture():
    with ThreadingHTTPServer(("127.0.0.1", 0), ResponsesFixture) as server:
        server.inputs = []
        background = threading.Thread(target=server.serve_forever, daemon=True)
        background.start()
        try:
            yield server
        finally:
            server.shutdown()
            background.join()


@unittest.skipUnless(
    os.environ.get("DUALCODEX_NATIVE_TESTS") == "1" and shutil.which("codex"),
    "Set DUALCODEX_NATIVE_TESTS=1 with official Codex installed",
)
class NativeTests(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory(prefix="dualcodex-native-")
        self.addCleanup(sandbox.cleanup)
        self.base = Path(sandbox.name).resolve()
        self.store = Store(self.base / "dualcodex")
        self.native = Native(self.store)
        self.project = self.base / "project"
        self.project.mkdir()
        self.original = self.base / "standalone"
        self.original.mkdir(mode=0o700)
        self.home = self.store.profiles_root / "0123456789abcde0"
        self.home.mkdir(mode=0o700)
        prepare(self.home, "file", None)
        with self.store.transaction(write=True) as db:
            # Supply a ready fixture profile to test the real CLI without any personal sign-in.
            db.execute(
                "INSERT INTO profiles VALUES (?, 'Fixture', 'file', 'ready', NULL, NULL)",
                (self.home.name,),
            )
            db.execute(
                "UPDATE settings SET active = ?, codex_path = ?",
                (self.home.name, self.native.binary()),
            )
        self.env = {
            **os.environ,
            "DUALCODEX_HOME": str(self.store.root),
            "CODEX_HOME": str(self.original),
            "NO_PROXY": "127.0.0.1,localhost",
            "TERM": "xterm-256color",
        }

    def wrapper(self, *args, code=0):
        return self.run_command(
            [sys.executable, "-m", "dualcodex.cli", *args], self.env, code=code
        )

    def native_command(self, *args):
        return self.run_command(
            [self.native.binary(), *args], {**self.env, "CODEX_HOME": str(self.home)}
        )

    def run_command(self, args, env, *, code=0):
        process = subprocess.run(
            args,
            env=env,
            cwd=self.project,
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(process.returncode, code, process.stderr)
        return process.stdout

    def check_interactive_resume(self, session):
        pid, master = pty.fork()
        if pid == 0:
            os.chdir(self.project)
            args = [
                self.native.binary(),
                "resume",
                session,
                "--no-daemon",
                "--no-alt-screen",
                "--include-non-interactive",
            ]
            os.execve(args[0], args, {**self.env, "CODEX_HOME": str(self.home)})
        output = bytearray()
        expected = b"Second native fixture prompt."
        status = None
        try:
            fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
            deadline = time.monotonic() + 20
            keys = [b"/quit", b"\r", b"\x03", b"\x03"]
            next_key = 0
            while time.monotonic() < deadline:
                if select.select([master], [], [], 0.12)[0]:
                    try:
                        data = os.read(master, 65536)
                    except OSError as error:
                        if error.errno != errno.EIO:
                            raise
                        data = b""
                    output.extend(data)
                if expected in output and keys and time.monotonic() >= next_key:
                    os.write(master, keys.pop(0))
                    next_key = time.monotonic() + 0.35
                reaped, status = os.waitpid(pid, os.WNOHANG)
                if reaped:
                    break
                status = None
            self.assertIn(expected, output[-65536:])
            self.assertIsNotNone(
                status,
                f"Native TUI did not exit after keyboard input: {output[-1500:]!r}",
            )
            self.assertIn(os.waitstatus_to_exitcode(status), (0, 130, -signal.SIGINT))
        finally:
            if status is None:
                os.killpg(pid, signal.SIGTERM)
                os.waitpid(pid, 0)
            os.close(master)

    def test_signed_out_native_app_server_and_auth_status(self):
        version, _ = self.native.version()
        self.assertTrue(version.startswith("codex-cli "))
        self.assertEqual(
            json.loads(self.wrapper("doctor", "--json"))["codex_version"], version
        )
        self.assertIn("Codex CLI", self.wrapper("start", "--help"))
        self.wrapper("start", code=1)
        self.assertEqual(list(self.original.iterdir()), [])
        with connection(self.native, self.home, timeout=6) as client:
            account = client.request("account/read", {"refreshToken": False})
            self.assertIsNone(account["account"])
            with self.assertRaises(ProtocolError) as error:
                client.request("account/rateLimits/read")
            self.assertEqual(error.exception.kind, "auth")
            self.assertEqual(list_threads(client)["sessions"], [])
        self.assertEqual(self.native.auth_status(self.store.selected()), "signed_out")
        self.assertFalse((self.home / "auth.json").exists())
        self.assertEqual(list(self.original.iterdir()), [])

    def test_real_config_mcp_and_skill_discovery(self):
        config = self.home / "config.toml"
        with config.open("a") as stream:
            stream.write(
                '\napproval_policy = "on-request"\nsandbox_mode = "read-only"\n'
                '[mcp_servers.fixture]\ncommand = "true"\n'
            )
        instruction = self.project / "AGENTS.md"
        instruction.write_text("Keep the fixture local.\n")
        skill = self.home / "skills/local-fixture"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text(
            "---\nname: local-fixture\ndescription: Demonstrates fixture discovery.\n---\nStay local.\n"
        )
        output = self.native_command("mcp", "list", "--json")
        self.assertIn("fixture", output)
        market = self.base / "marketplace"
        manifest = market / ".agents/plugins/marketplace.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text(
            json.dumps(
                {
                    "name": "fixture-market",
                    "plugins": [
                        {
                            "name": "fixture-plugin",
                            "source": {"source": "local", "path": "./fixture-plugin"},
                        }
                    ],
                }
            )
        )
        plugin = market / "fixture-plugin/.codex-plugin/plugin.json"
        plugin.parent.mkdir(parents=True)
        plugin.write_text(
            json.dumps(
                {"name": "fixture-plugin", "version": "1.0.0", "description": "Fixture"}
            )
        )
        self.native_command("plugin", "marketplace", "add", str(market), "--json")
        self.native_command(
            "plugin", "add", "fixture-plugin@fixture-market", "--json"
        )
        installed = self.native_command(
            "plugin", "list", "--marketplace", "fixture-market", "--json"
        )
        self.assertIn("fixture-plugin", installed)
        with connection(self.native, self.home, timeout=6) as client:
            result = client.request("skills/list", {"cwds": [str(self.project)]})
            self.assertIn("local-fixture", json.dumps(result))
            thread = client.request(
                "thread/start", {"ephemeral": True, "cwd": str(self.project)}
            )
            self.assertIn(str(instruction), json.dumps(thread["instructionSources"]))
            self.assertEqual(thread["approvalPolicy"], "on-request")
            self.assertEqual(thread["sandbox"]["type"], "readOnly")

    def test_real_native_exec_resume_and_session_excerpts(self):
        with responses_fixture() as fixture:
            with (self.home / "config.toml").open("a") as stream:
                stream.write(f"""\nmodel_provider = "fixture"
model = "gpt-5"
[model_providers.fixture]
name = "Fixture"
base_url = "http://127.0.0.1:{fixture.server_port}/v1"
wire_api = "responses"
requires_openai_auth = false
request_max_retries = 0
stream_max_retries = 0
""")
            initial = self.native_command(
                "exec",
                "--json",
                "--skip-git-repo-check",
                "First native fixture prompt.",
            )
            resumed = self.native_command(
                "exec",
                "resume",
                "--last",
                "--json",
                "--skip-git-repo-check",
                "Second native fixture prompt.",
            )
            id_from = lambda text: next(
                item["thread_id"]
                for line in text.splitlines()
                if (item := json.loads(line))["type"] == "thread.started"
            )
            session = id_from(initial)
            self.assertEqual(session, id_from(resumed))
            self.assertIn("Native fixture reply.", resumed)
            self.assertEqual(len(fixture.inputs), 2)
            self.assertIn("First native fixture prompt.", json.dumps(fixture.inputs[1]))
        with connection(self.native, self.home, timeout=6) as client:
            report = list_threads(client, all_sources=True)
            self.assertIn(session, [item["id"] for item in report["sessions"]])
            thread, excerpt = read_thread(client, session, turns=2)
            self.assertEqual(thread["cwd"], str(self.project))
            self.assertIn("Second native fixture prompt.", excerpt)
        self.assertTrue((self.home / "sessions").is_dir())
        self.assertEqual(list(self.original.iterdir()), [])
        self.check_interactive_resume(session)


if __name__ == "__main__":
    unittest.main()
