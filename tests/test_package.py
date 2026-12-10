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
            binary = base / "bin/dualcodex"

            def run(*args):
                process = subprocess.run(
                    args,
                    cwd=PROJECT,
                    env=env,
                    text=True,
                    capture_output=True,
                    timeout=60,
                    check=False,
                )
                self.assertEqual(
                    process.returncode, 0, (process.stdout, process.stderr)
                )
                return process.stdout

            run(str(PROJECT / "install.sh"))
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
                manifest.read_text().replace('version = "1.0.0"', 'version = "1.0.1"')
            )
            run("uv", "build", "--wheel", "--out-dir", str(base), str(source))
            wheel = base / "dualcodex-1.0.1-py3-none-any.whl"
            run(str(binary), "update", str(wheel))
            self.assertEqual(run(str(binary), "--version").strip(), "dualcodex 1.0.1")
            self.assertEqual(
                json.loads(run(str(binary), "status", "--json"))["active_account"],
                "Fixture",
            )
            self.assertEqual(len(list(store.backups.glob("*.sqlite3"))), 1)

            run(str(PROJECT / "uninstall.sh"))
            self.assertFalse(binary.exists())
            self.assertEqual(store.settings()["active"], profile)
            self.assertEqual(sentinel.read_text(), "existing Codex history")


if __name__ == "__main__":
    unittest.main()
