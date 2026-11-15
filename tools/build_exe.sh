#!/bin/sh
# The program for this OS in dist/local/pidscope/ (pidscope or pidscope.exe, with _internal/ beside it), with the
# blackbox decoders inside and pidscope-ml's plant model and filter advisor as pidscope-engine/ beside it (pidscope-ml's
# release of it for this OS, named by PIDSCOPE_BUILD_ENGINE: its archive or folder; unset or "none" leaves them out).
# Linux builds for others: tools/build_exe_linux.sh (this machine's glibc would be the floor here; that one packs the
# folder into an AppImage).
#   tools/build_exe.sh
#   PIDSCOPE_BUILD_DECODER=/path/blackbox_decode PIDSCOPE_BUILD_DECODER_INAV=/path/blackbox_decode_INAV tools/build_exe.sh
# The decoders default to the ones on the PATH. Needs: pip install -e '.[gui,build]'
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
PY=${PYTHON:-$ROOT/.venv/bin/python}
: "${PIDSCOPE_BUILD_DECODER:=$(command -v blackbox_decode || echo blackbox_decode)}"
: "${PIDSCOPE_BUILD_DECODER_INAV:=$(command -v blackbox_decode_INAV || echo blackbox_decode_INAV)}"
ENGINE=${PIDSCOPE_BUILD_ENGINE:-none}
export PIDSCOPE_BUILD_DECODER PIDSCOPE_BUILD_DECODER_INAV
"$PY" -m PyInstaller --noconfirm --clean --distpath "$ROOT/dist/local" --workpath "$ROOT/build" \
    "$ROOT/packaging/pidscope.spec"
if [ "$ENGINE" != none ]; then
    rm -rf "$ROOT/dist/local/pidscope/pidscope-engine"
    cp -r "$(sh "$ROOT/tools/engine_dir.sh" "$ENGINE" "$ROOT/build/engine-local")" \
        "$ROOT/dist/local/pidscope/pidscope-engine"
fi
ls -l "$ROOT/dist/local/pidscope"
