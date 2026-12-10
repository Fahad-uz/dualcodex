#!/bin/sh
set -eu

root=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
if ! command -v python3 >/dev/null 2>&1 || ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
    printf '%s\n' 'Install Python 3.11 or newer before running this installer.' >&2
    exit 1
fi
if [ "$#" -eq 0 ]; then
    set -- "$root"
fi
python3 -I "$root/src/dualcodex/installer.py" "$@"
printf '%s\n' 'Run terminal-profile-handoff setup to connect an authorized ChatGPT account.'
