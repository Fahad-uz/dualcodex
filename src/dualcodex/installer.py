"""Install a reviewed local build using a patched uv and pinned dependencies."""

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from email.parser import BytesParser
from pathlib import Path

PACKAGE = "terminal-profile-handoff"
MIN_UV = (0, 13, 4)
UV_VERSION = re.compile(r"uv (\d{1,6})\.(\d{1,6})\.(\d{1,6})(?: \([^\r\n]*\))?")
UV_ENV_NAMES = {"UV_CACHE_DIR", "UV_TOOL_DIR", "UV_TOOL_BIN_DIR"}


class InstallError(Exception):
    """An install or update was rejected or failed."""


def require_patched_uv():
    uv = shutil.which("uv")
    if uv:
        try:
            result = subprocess.run(
                [uv, "--version"], capture_output=True, text=True, timeout=5, check=False
            )
            match = (
                UV_VERSION.fullmatch(result.stdout.strip()) if result.returncode == 0 else None
            )
            if match and tuple(map(int, match.groups())) >= MIN_UV:
                return uv
        except (OSError, UnicodeError, subprocess.TimeoutExpired):
            pass
    raise InstallError("Install a trusted stable uv 0.13.4 or newer and retry.")


def trusted_inputs(source, expected_digest):
    source = source.expanduser().resolve()
    if source.is_dir():
        if expected_digest is not None:
            raise InstallError("--sha256 applies to wheels. Verify source against a trusted Git revision.")
        try:
            with (source / "pyproject.toml").open("rb") as stream:
                name = tomllib.load(stream).get("project", {}).get("name")
        except (OSError, ValueError, AttributeError):
            name = None
        if name != PACKAGE:
            raise InstallError("Supply a trusted Terminal Profile Handoff source checkout.")
    elif source.is_file() and source.suffix == ".whl":
        if expected_digest is None or not re.fullmatch(r"[0-9a-fA-F]{64}", expected_digest):
            raise InstallError("Supply --sha256 with the wheel's verified SHA-256 digest.")
    else:
        raise InstallError("Supply a trusted source checkout or a verified local wheel.")
    return source


def install_build(uv, source, expected_digest, *, before_install=None):
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("UV_") or key in UV_ENV_NAMES
    }
    common = [uv, "--no-config", "--no-python-downloads", "--no-progress"]

    def run(args):
        subprocess.run([*common, *args], env=env, check=True)

    with tempfile.TemporaryDirectory(prefix="profile-handoff-install-") as directory:
        staging = Path(directory)
        if source.is_dir():
            constraints = Path(__file__).with_name("build-constraints.txt")
            run([
                "build",
                "--wheel",
                "--python", sys.executable,
                "--out-dir", str(staging),
                "--default-index", "https://pypi.org/simple",
                "--build-constraints", str(constraints),
                "--require-hashes",
                str(source),
            ])
            wheels = list(staging.glob("*.whl"))
            if len(wheels) != 1:
                raise InstallError("The source build did not produce exactly one wheel.")
            wheel = wheels[0]
        else:
            wheel = staging / source.name
            shutil.copyfile(source, wheel)
            with wheel.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if digest != expected_digest.lower():
                raise InstallError("The wheel does not match the supplied SHA-256 digest.")

        validate_wheel(wheel)
        if before_install is not None:
            before_install()
        run([
            "tool", "install", "--python", sys.executable, "--no-index", "--no-build",
            "--offline", "--reinstall", str(wheel),
        ])


def validate_wheel(wheel):
    try:
        with zipfile.ZipFile(wheel) as archive:
            metadata = [n for n in archive.namelist() if n.endswith(".dist-info/METADATA")]
            if len(metadata) == 1:
                with archive.open(metadata[0]) as stream:
                    package = BytesParser().parsebytes(stream.read(65536), headersonly=True)
                if package.get("Name") == PACKAGE:
                    return
    except (OSError, ValueError, zipfile.BadZipFile):
        pass
    raise InstallError("The wheel is not a Terminal Profile Handoff build.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--sha256", help="Verified wheel digest")
    options = parser.parse_args()
    try:
        uv = require_patched_uv()
        source = trusted_inputs(options.source, options.sha256)
        install_build(uv, source, options.sha256)
    except (InstallError, OSError, subprocess.CalledProcessError) as error:
        print(f"terminal-profile-handoff: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
