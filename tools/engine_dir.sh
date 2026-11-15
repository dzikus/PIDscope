#!/bin/sh
# The folder of a ready pidscope-engine (its executable inside) for the build: PIDSCOPE_BUILD_ENGINE names that
# folder, a folder holding it, or pidscope-ml's release archive for the target (.tar.gz, .zip), unpacked into WORK.
# pidscope-ml builds, checks and releases the engine; the program only carries it.
#   tools/engine_dir.sh ENGINE WORK
set -eu
SRC=$1
WORK=$2
if [ -f "$SRC" ]; then
    rm -rf "$WORK"
    mkdir -p "$WORK"
    case "$SRC" in
        *.zip) python3 -m zipfile -e "$SRC" "$WORK" ;;
        *) tar -xf "$SRC" -C "$WORK" ;;
    esac
    SRC=$WORK
fi
EXE=$(find "$SRC" -maxdepth 2 -type f \( -name pidscope-engine -o -name pidscope-engine.exe \) | head -1)
[ -n "$EXE" ] || { echo "no pidscope-engine in $1" >&2; exit 1; }
cd "$(dirname "$EXE")" && pwd
