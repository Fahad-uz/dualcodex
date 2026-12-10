import subprocess
import uuid
from datetime import UTC, datetime

from .errors import DualCodexError
from .installer import InstallError, install_build, require_patched_uv, trusted_inputs


def backup_path(store):
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return store.backups / f"state-{timestamp}-{uuid.uuid4().hex[:8]}.sqlite3"


def update(store, source, *, expected_digest=None):
    try:
        uv = require_patched_uv()
        source = trusted_inputs(source, expected_digest)
    except InstallError as error:
        raise DualCodexError(str(error)) from None

    def save_backup():
        backup = backup_path(store)
        store.backup(backup)
        print(f"Saved a settings and account backup at {backup}", flush=True)

    try:
        install_build(uv, source, expected_digest, before_install=save_backup)
    except (InstallError, OSError, subprocess.CalledProcessError) as error:
        raise DualCodexError(f"Update failed: {error}") from None
