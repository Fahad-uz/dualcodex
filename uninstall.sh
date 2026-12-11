#!/bin/sh
set -eu
if ! command -v uv >/dev/null 2>&1; then
    printf '%s\n' 'uv is required to uninstall the DualCodex command.' >&2
    exit 1
fi
uv tool uninstall dualcodex
printf '%s\n' 'DualCodex settings, signed-in profiles and history are retained for reinstallation.'
