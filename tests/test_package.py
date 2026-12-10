import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from dualcodex.storage import Store

PROJECT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(
    os.environ.get("DUALCODEX_PACKAGE_TESTS") == "1" and shutil.which("uv"),
    "Set DUALCODEX_PACKAGE_TESTS=1 with uv installed",
)
class PackageTests(unittest.TestCase):
    def test_install_upgrade_and_uninstall_preserve_state(self):
        with tempfile.TemporaryDirectory(prefix="dualcodex-package-") as directory:
            base = Path(directory).resolve()
            store = Store(base / "data")
            profile = "0123456789abcde0"
            with store.transaction(write=True) as db:
                db.execute(
                    "INSERT INTO profiles VALUES (?, 'Fixture', 'keyring', 'ready', NULL, NULL)",
                    (profile,),
                )
                db.execute("UPDATE settings SET active = ?", (profile,))
            native_home = base / "standalone"
            native_home.mkdir()
            sentinel = native_home / "history"
            sentinel.write_text("existing Codex history")
            env = {
                **os.environ,
                "UV_TOOL_DIR": str(base / "tools"),
                "UV_TOOL_BIN_DIR": str(base / "bin"),
                "DUALCODEX_HOME": str(store.root),
                "CODEX_HOME": str(native_home),
            }
            binary = base / "bin/terminal-profile-handoff"
            legacy = base / "bin/dualcodex"

            def run(*args, code=0, overrides=None):
                process = subprocess.run(
                    args,
                    cwd=PROJECT,
                    env={**env, **(overrides or {})},
                    text=True,
                    capture_output=True,
                    timeout=60,
                    check=False,
                )
                self.assertEqual(
                    process.returncode, code, (process.stdout, process.stderr)
                )
                return process.stdout if code == 0 else process.stderr

            old_bin = base / "old"
            old_bin.mkdir()
            probe = old_bin / "uv"
            probe.write_text("#!/bin/sh\n[ \"$1\" = --version ] || exit 42\nprintf '%s\\n' 'uv 0.12.5'\n")
            probe.chmod(0o700)
            old_path = {"PATH": f"{old_bin}:{env['PATH']}"}
            self.assertIn(
                "0.13.4 or newer", run(str(PROJECT / "install.sh"), code=1, overrides=old_path)
            )
            self.assertFalse(binary.exists())
            run(str(PROJECT / "install.sh"))
            self.assertTrue(legacy.exists())
            self.assertEqual(
                json.loads(run(str(binary), "status", "--json"))["active_account"],
                "Fixture",
            )

            source = base / "release"
            shutil.copytree(
                PROJECT,
                source,
                ignore=shutil.ignore_patterns(
                    ".venv", "dist", ".*cache", "__pycache__", ".git"
                ),
            )
            manifest = source / "pyproject.toml"
            manifest.write_text(
                manifest.read_text().replace('version = "2.0.0"', 'version = "2.0.1"')
            )
            run(
                "uv", "build", "--wheel", "--require-hashes", "--build-constraints",
                str(source / "src/dualcodex/build-constraints.txt"),
                "--out-dir", str(base), str(source),
            )
            wheel = base / "terminal_profile_handoff-2.0.1-py3-none-any.whl"
            with wheel.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            self.assertIn("--sha256", run(str(binary), "update", str(wheel), code=1))
            self.assertIn(
                "0.13.4 or newer",
                run(str(binary), "update", str(wheel), "--sha256", digest, code=1, overrides=old_path),
            )
            self.assertEqual(len(list(store.backups.glob("*.sqlite3"))), 0)
            self.assertIn(
                "does not match",
                run(str(binary), "update", str(wheel), "--sha256", "0" * 64, code=1),
            )
            self.assertEqual(len(list(store.backups.glob("*.sqlite3"))), 0)
            self.assertEqual(run(str(binary), "--version").strip(), "terminal-profile-handoff 2.0.0")
            run(str(binary), "update", str(wheel), "--sha256", digest)
            self.assertEqual(run(str(binary), "--version").strip(), "terminal-profile-handoff 2.0.1")
            self.assertEqual(
                json.loads(run(str(binary), "status", "--json"))["active_account"],
                "Fixture",
            )
            self.assertEqual(len(list(store.backups.glob("*.sqlite3"))), 1)

            run(str(PROJECT / "uninstall.sh"))
            self.assertFalse(binary.exists())
            self.assertFalse(legacy.exists())
            self.assertEqual(store.settings()["active"], profile)
            self.assertEqual(sentinel.read_text(), "existing Codex history")


if __name__ == "__main__":
    unittest.main()
