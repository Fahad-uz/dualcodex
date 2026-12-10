import shutil
import subprocess
import tomllib
import uuid
import zipfile
from datetime import UTC, datetime
from email.parser import BytesParser

from .errors import DualCodexError


def backup_path(store):
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return store.backups / f"state-{timestamp}-{uuid.uuid4().hex[:8]}.sqlite3"


def check_source(source):
    try:
        if source.is_dir():
            with (source / "pyproject.toml").open("rb") as stream:
                return (
                    tomllib.load(stream).get("project", {}).get("name") == "dualcodex"
                )
        if source.suffix == ".whl":
            with zipfile.ZipFile(source) as wheel:
                metadata = [
                    name
                    for name in wheel.namelist()
                    if name.endswith(".dist-info/METADATA")
                ]
                if len(metadata) == 1:
                    with wheel.open(metadata[0]) as stream:
                        message = BytesParser().parsebytes(
                            stream.read(65536), headersonly=True
                        )
                    return message.get("Name", "").lower() == "dualcodex"
    except (OSError, ValueError, zipfile.BadZipFile):
        return False
    return False


def update(store, source):
    source = source.expanduser().resolve()
    if not check_source(source):
        raise DualCodexError("Supply a trusted DualCodex source directory or wheel.")
    uv = shutil.which("uv")
    if not uv:
        raise DualCodexError("Install uv to update DualCodex with this command.")
    backup = backup_path(store)
    store.backup(backup)
    print(f"Saved a settings and account backup at {backup}", flush=True)
    result = subprocess.run(
        [uv, "tool", "install", "--reinstall-package", "dualcodex", str(source)],
        check=False,
    )
    if result.returncode:
        raise DualCodexError(
            "The installer reported an error. The settings backup is available."
        )
