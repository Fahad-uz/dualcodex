import json
import os
import pty
import select
import shlex
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
from contextlib import closing
from pathlib import Path

from fake_codex import SESSION_ID


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="dualcodex-test-")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base / "state"
        self.project = self.base / "project"
        self.project.mkdir()
        self.trace = self.base / "trace.jsonl"
        self.original = self.base / "original"
        self.original.mkdir()
        self.original_sentinel = self.original / "native-history"
        self.original_sentinel.write_text("original stays intact")
        self.env = {
            **os.environ,
            "DUALCODEX_HOME": str(self.root),
            "CODEX_HOME": str(self.original),
            "DUAL_TEST_TRACE": str(self.trace),
            "DUAL_TEST_PROJECT": str(self.project),
            "CODEX_ACCESS_TOKEN": "fake-ambient-token",
        }
        self.native = self.base / "codex"
        fixture = Path(__file__).with_name("fake_codex.py")
        self.native.write_text(
            f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(fixture))} "$@"\n'
        )
        self.native.chmod(0o700)
        self.call("config", "--codex", str(self.native))
        self.cmd = [sys.executable, "-m", "dualcodex.cli"]

    def call(self, *args, code=0, env=None, cwd=None):
        result = subprocess.run(
            [sys.executable, "-m", "dualcodex.cli", *args],
            env={**self.env, **(env or {})},
            cwd=cwd or self.project,
            text=True,
            capture_output=True,
            timeout=15,
            check=False,
        )
        self.assertEqual(result.returncode, code, (result.stdout, result.stderr))
        return result.stdout, result.stderr

    def connect(self, name, identity, *, setup=False, extra=("--clean",)):
        self.call(
            "setup" if setup else "add",
            name,
            *extra,
            env={"DUAL_TEST_ACCOUNT": identity},
        )

    def connect_two(self):
        self.connect("Main", "main", setup=True)
        self.connect("Secondary", "secondary")
        self.call("switch", "main")

    def read_json(self, *args):
        return json.loads(self.call(*args, "--json")[0])

    def events(self):
        return [json.loads(event) for event in self.trace.read_text().splitlines()]

    def accounts(self):
        return {record["name"]: record for record in self.read_json("accounts")}

    def usage(self, *, force=True):
        return {
            record["name"]: record
            for record in self.read_json("usage", *(["--refresh"] if force else []))[
                "accounts"
            ]
        }

    def set_mode(self, name, mode):
        profile = Path(self.accounts()[name]["home"])
        (profile / ".mock-mode").write_text(mode)
        with closing(sqlite3.connect(self.root / "state.sqlite3")) as db, db:
            db.execute(
                "UPDATE usage SET retry_at = 0 WHERE profile = ?", (profile.name,)
            )

    def test_two_accounts_restart_and_rename_keep_selection(self):
        self.connect_two()
        rows = self.accounts()
        self.assertNotEqual(rows["Main"]["home"], rows["Secondary"]["home"])
        self.assertEqual(
            (Path(rows["Main"]["home"]) / ".mock-identity").read_text(), "main"
        )
        self.assertEqual(
            (Path(rows["Secondary"]["home"]) / ".mock-identity").read_text(),
            "secondary",
        )
        self.assertEqual(self.read_json("status")["active_account"], "Main")
        self.call("switch", "secondary")
        self.call("rename", "Secondary", "Side Account")
        self.assertEqual(self.read_json("status")["active_account"], "Side Account")
        self.assertEqual(
            self.accounts()["Side Account"]["home"], rows["Secondary"]["home"]
        )
        self.assertEqual(self.original_sentinel.read_text(), "original stays intact")

    def test_forward_exact_args_environment_and_resume(self):
        self.connect_two()
        native_flags = [
            "-C",
            str(self.project),
            "-m",
            "example",
            "--image",
            "space name.png",
            "-c",
            'model_reasoning_effort="high"',
            "--",
            "$() literal text",
        ]
        self.call("start", *native_flags, code=17)
        self.call("resume", "--last", "--include-non-interactive", code=17)
        launches = [event for event in self.events() if "launch" in event]
        self.assertEqual(launches[0]["launch"], native_flags)
        self.assertEqual(
            launches[1]["launch"], ["resume", "--last", "--include-non-interactive"]
        )
        self.assertEqual(launches[0]["cwd"], str(self.project.resolve()))
        self.assertFalse(launches[0]["credential_env"])
        self.assertEqual(self.read_json("status")["active_account"], "Main")

    def test_terminal_io_and_signal_passthrough(self):
        self.connect_two()
        master, slave = pty.openpty()
        proc = subprocess.Popen(
            [*self.cmd, "start", "pty-test"],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            env=self.env,
            cwd=self.project,
        )
        os.close(slave)
        observed = bytearray()
        try:
            deadline = time.monotonic() + 8
            while b"TTY READY" not in observed and time.monotonic() < deadline:
                if select.select([master], [], [], 0.1)[0]:
                    observed.extend(os.read(master, 4096))
            self.assertIn(b"TTY READY", observed)
            os.write(master, b"native input\n")
            while b"INPUT native input" not in observed and time.monotonic() < deadline:
                if select.select([master], [], [], 0.1)[0]:
                    observed.extend(os.read(master, 4096))
            os.write(master, b"done\n")
            self.assertEqual(proc.wait(timeout=4), 17)
            self.assertIn(b"INPUT native input", observed)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            os.close(master)
        event = self.events()[-1]
        self.assertTrue(event["stdin_is_tty"])
        self.assertTrue(event["stdout_is_tty"])

        proc = subprocess.Popen(
            [*self.cmd, "start", "hold"], env=self.env, cwd=self.project
        )
        try:
            self.wait_for_hold()
            proc.send_signal(signal.SIGTERM)
            self.assertEqual(proc.wait(timeout=4), -signal.SIGTERM)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()

    def wait_for_hold(self):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if any(event.get("launch") == ["hold"] for event in self.events()):
                return
            time.sleep(0.03)
        self.fail("The native process did not start")

    def test_usage_two_profiles_and_no_automatic_switch(self):
        self.connect_two()
        self.assertEqual(
            self.read_json("usage")["accounts"][0]["authentication"], "connected"
        )
        by_name = self.usage()
        self.assertEqual(by_name["Main"]["five_hour"]["remaining_percent"], 40)
        self.assertEqual(by_name["Secondary"]["five_hour"]["remaining_percent"], 90)
        self.assertEqual(by_name["Main"]["weekly"]["used_percent"], 20)
        self.assertEqual(by_name["Main"]["credits"]["balance"], "12.50")
        self.assertEqual(by_name["Main"]["available_reset_credits"], 0)
        self.assertGreater(by_name["Main"]["five_hour"]["seconds_until_reset"], 0)
        self.assertEqual(self.read_json("status")["active_account"], "Main")
        before = len(self.events())
        self.usage()
        self.assertEqual(len(self.events()), before)

    def test_unavailable_expired_network_and_rate_limited_usage(self):
        self.connect_two()
        original = self.usage()["Main"]
        for mode, expected_auth in (
            ("network", "unknown"),
            ("expired", "needs_attention"),
            ("unsupported", "unknown"),
            ("rate", "unknown"),
        ):
            with self.subTest(mode=mode):
                self.set_mode("Main", mode)
                record = self.usage()["Main"]
                self.assertEqual(record["usage_status"], "stale")
                self.assertEqual(record["authentication"], expected_auth)
                self.assertEqual(
                    record["last_successful_refresh"],
                    original["last_successful_refresh"],
                )
                self.assertNotIn("dummy-sensitive-value", record["problem"])
                self.assertTrue(record["active"])
        before = len(self.events())
        self.usage()
        self.assertEqual(len(self.events()), before)
        self.set_mode("Main", "unavailable")
        record = self.usage()["Main"]
        self.assertIsNone(record["five_hour"])
        self.assertIsNone(record["weekly"])
        self.assertIsNone(record["credits"])

    def test_active_session_does_not_prevent_other_profile_refresh(self):
        self.connect_two()
        original = self.usage()["Main"]["last_successful_refresh"]
        self.set_mode("Secondary", "unavailable")
        proc = subprocess.Popen(
            [*self.cmd, "start", "hold"], env=self.env, cwd=self.project
        )
        try:
            self.wait_for_hold()
            data = self.usage()
            self.assertEqual(data["Main"]["last_successful_refresh"], original)
            self.assertEqual(data["Main"]["usage_status"], "stale")
            self.assertIsNone(data["Secondary"]["five_hour"])
            self.assertIsNone(proc.poll())
            _, error = self.call("remove", "Main", "--clear-active", "--yes", code=1)
            self.assertIn("in use", error)
            self.assertEqual(self.read_json("status")["active_account"], "Main")
            self.call("start", "second terminal", code=17)
            self.call("switch", "Secondary")
            self.call("start", "third terminal", code=17)
            launches = [event for event in self.events() if "launch" in event]
            self.assertEqual(launches[-3]["home"], launches[-2]["home"])
            self.assertNotEqual(launches[-3]["home"], launches[-1]["home"])
            self.assertIsNone(proc.poll())
        finally:
            proc.terminate()
            proc.wait(timeout=4)

    def test_usage_watch_keyboard_and_json_records(self):
        self.connect_two()
        self.usage()
        master, slave = pty.openpty()
        command = [*self.cmd, "usage", "--watch"]
        process = subprocess.Popen(
            command,
            stdin=slave,
            stdout=slave,
            stderr=slave,
            env={**self.env, "TERM": "xterm-256color", "COLUMNS": "75", "LINES": "13"},
        )
        os.close(slave)
        try:
            output = bytearray()
            deadline = time.monotonic() + 5
            while b"q Quit" not in output and time.monotonic() < deadline:
                if select.select([master], [], [], 0.1)[0]:
                    output.extend(os.read(master, 8192))
            self.assertIn(b"DUALCODEX USAGE", output)
            self.assertIn(b"q Quit", output)
            os.write(master, b"jq")
            self.assertEqual(process.wait(timeout=5), 0)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            os.close(master)
        with subprocess.Popen(
            [*command, "--json"],
            env=self.env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            text=True,
        ) as process:
            try:
                self.assertTrue(select.select([process.stdout], [], [], 5)[0])
                record = json.loads(process.stdout.readline())
                self.assertEqual(record["active_account"], "Main")
                self.assertEqual(len(record["accounts"]), 2)
            finally:
                process.terminate()

    def test_template_preserves_mcp_skills_plugins_and_native_config(self):
        source = self.original
        (source / "config.toml").write_text(
            'model = "test-model"\napproval_policy = "on-request"\n'
            'sandbox_mode = "read-only"\ncli_auth_credentials_store = "auto"\n'
            'sqlite_home = "/tmp/shared"\n[mcp_servers.local]\ncommand = "local-tool"\n'
            '[plugins."example@local"]\nenabled = true\n'
        )
        (source / "dev.config.toml").write_text('model = "profile-model"\n')
        (source / "auth.json").write_text("credential sentinel")
        (source / "AGENTS.md").write_text("project guidance")
        plugin = source / "plugins/cache/local/example/1.0"
        plugin.mkdir(parents=True)
        (plugin / "plugin.json").write_text("{}")
        skill = source / "skills/example"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("skill data")
        (skill / "bad-link").symlink_to(source / "auth.json")
        self.connect("Main", "main", extra=("--template", str(source)))
        home = Path(self.accounts()["Main"]["home"])
        settings = tomllib.loads((home / "config.toml").read_text())
        self.assertEqual(settings["cli_auth_credentials_store"], "keyring")
        self.assertEqual(settings["approval_policy"], "on-request")
        self.assertEqual(settings["sandbox_mode"], "read-only")
        self.assertEqual(settings["mcp_servers"]["local"]["command"], "local-tool")
        self.assertTrue(settings["plugins"]["example@local"]["enabled"])
        self.assertNotIn("sqlite_home", settings)
        self.assertEqual((home / "skills/example/SKILL.md").read_text(), "skill data")
        self.assertEqual((home / "AGENTS.md").read_text(), "project guidance")
        self.assertTrue(
            (home / "plugins/cache/local/example/1.0/plugin.json").is_file()
        )
        self.assertTrue((home / "dev.config.toml").is_file())
        self.assertFalse((home / "auth.json").exists())
        self.assertFalse((home / "skills/example/bad-link").exists())
        self.assertEqual((source / "auth.json").read_text(), "credential sentinel")

    def test_sessions_checkpoint_and_explicit_import(self):
        self.connect_two()
        data = self.read_json("sessions")
        self.assertEqual(data["sessions"][0]["id"], SESSION_ID)
        notes = self.base / "notes.json"
        notes.write_text(
            json.dumps(
                {"objective": "Build a test app", "next_steps": "Add validation"}
            )
        )
        (self.project / "AGENTS.md").write_text("Check test coverage")
        destination = self.base / "handover.json"
        self.call(
            "checkpoint",
            "--session",
            SESSION_ID,
            "--turns",
            "2",
            "--notes",
            str(notes),
            "--include-instructions",
            "--output",
            str(destination),
        )
        saved = destination.read_text()
        self.assertIn("Build a test app", saved)
        self.assertIn("Check test coverage", saved)
        self.assertIn("Implemented the project skeleton.", saved)
        self.assertNotIn("dummy-sensitive-value", saved)
        self.assertEqual(destination.stat().st_mode & 0o777, 0o600)
        self.call("start", "--checkpoint", str(destination), code=1)
        self.call("switch", "Secondary")
        self.call("start", "--checkpoint", str(destination), "--approve", code=17)
        launch = self.events()[-1]
        self.assertIn("Add validation", launch["launch"][1])
        self.assertEqual(launch["launch"][0], "--")
        self.assertEqual(launch["cwd"], str(self.project.resolve()))
        self.assertEqual(launch["home"], self.accounts()["Secondary"]["home"])
        self.call("checkpoint", "--output", str(destination), code=1)
        self.assertEqual(destination.read_text(), saved)

    def test_failed_authentication_identity_mismatch_and_recovery(self):
        self.call("setup", "Main", "--clean", env={"DUAL_TEST_LOGIN_FAIL": "1"}, code=1)
        self.call("switch", "Main", code=1)
        self.call("login", "Main")
        self.call("switch", "Main")
        self.call("login", "Main", env={"DUAL_TEST_ACCOUNT": "wrong"}, code=1)
        self.call("start", code=1)
        self.assertEqual(self.read_json("status")["active_account"], "Main")
        self.call("login", "Main")
        self.call("login", "Main", "--verify")
        self.call("start", code=17)

    def test_add_requires_a_distinct_chatgpt_identity(self):
        self.connect("Main", "main", setup=True)
        self.call("switch", "Main")
        _, error = self.call(
            "add", "Secondary", "--clean", env={"DUAL_TEST_ACCOUNT": "main"}, code=1
        )
        self.assertIn("already registered as Main", error)
        self.call("switch", "Secondary", code=1)
        self.call("login", "Secondary", env={"DUAL_TEST_ACCOUNT": "secondary"})
        self.assertEqual(self.accounts()["Secondary"]["state"], "ready")
        self.assertEqual(self.read_json("status")["active_account"], "Main")

    def test_remove_failure_then_retry_retains_original_and_managed_history(self):
        self.connect_two()
        home = Path(self.accounts()["Main"]["home"])
        history = home / "history"
        history.write_text("retain this conversation")
        self.call("remove", "Main", "--yes", code=1)
        self.call(
            "remove",
            "Main",
            "--clear-active",
            "--yes",
            code=1,
            env={"DUAL_TEST_LOGOUT_FAIL": "1"},
        )
        self.assertEqual(self.read_json("status")["active_account"], "Main")
        self.call("remove", "Main", "--clear-active", "--yes")
        self.assertIsNone(self.read_json("status")["active_account"])
        self.assertEqual(history.read_text(), "retain this conversation")
        self.assertFalse((home / ".mock-identity").exists())
        self.assertEqual(self.original_sentinel.read_text(), "original stays intact")
        self.assertIn("Secondary", self.accounts())

    def test_backup_and_configuration_survive_another_invocation(self):
        self.connect_two()
        backup = self.base / "backup.sqlite3"
        self.call("config", "--interval", "123", "--backup", str(backup))
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        with closing(sqlite3.connect(backup)) as db:
            self.assertEqual(
                db.execute("SELECT interval FROM settings").fetchone()[0], 123
            )
        self.assertEqual(self.read_json("config")["interval"], 123)
        self.assertEqual(self.read_json("status")["active_account"], "Main")


if __name__ == "__main__":
    unittest.main()
