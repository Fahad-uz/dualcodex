#!/bin/sh
set -eu
if ! command -v uv >/dev/null 2>&1; then
    printf '%s\n' 'Install uv first (https://docs.astral.sh/uv/getting-started/installation/).' >&2
    exit 1
fi
if [ "$#" -gt 1 ]; then
    printf '%s\n' 'Usage: ./install.sh [path-to-dualcodex-wheel]' >&2
    exit 2
fi
if [ "$#" -eq 1 ]; then
    case "$1" in
        /*) source=$1 ;;
        *) source="$(pwd)/$1" ;;
    esac
    case "$source" in
        */dualcodex-*.whl) ;;
        *) printf '%s\n' 'Choose a local DualCodex wheel.' >&2; exit 2 ;;
    esac
else
    source=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
fi
uv tool install --reinstall-package dualcodex "$source"
printf '%s\n' 'Run dualcodex setup to connect a ChatGPT account.'
