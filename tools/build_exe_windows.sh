#!/bin/sh
# The Windows program in dist/pidscope-windows/ (pidscope.exe and _internal/ beside it) and the same folder zipped,
# dist/pidscope-windows.zip, built on Linux: Windows CPython and PyInstaller under Wine. pidscope-ml's plant model and
# filter advisor go in as a program of their own, pidscope-engine/ beside pidscope.exe: pidscope-ml's Windows x86_64
# release of it, named by PIDSCOPE_BUILD_ENGINE (its archive or folder, tools/engine_dir.sh; unset or "none" leaves
# them out). A folder, not one .exe: that unpacked all ~400 MB to a temporary folder at every start.
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
ENGINE=${PIDSCOPE_BUILD_ENGINE:-none}
IMAGE=pidscope-py-windows
docker build -t "$IMAGE" --build-context decoder="$ROOT/packaging/decoder" "$ROOT/packaging/windows"
mkdir -p "$ROOT/dist"
if [ "$ENGINE" = none ]; then EMOUNT=""; else EMOUNT="-v $(sh "$ROOT/tools/engine_dir.sh" "$ENGINE" "$ROOT/build/engine-windows"):/engine:ro"; fi
# the Wine prefix belongs to root in the image: build as root, hand the result over after
# shellcheck disable=SC2086
docker run --rm $EMOUNT -v "$ROOT:/src:ro" -v "$ROOT/dist:/out" "$IMAGE" sh -c "
    set -e
    wine /opt/winpy/python.exe -m PyInstaller --noconfirm --clean --distpath 'Z:\\tmp\\dist' \
        --workpath 'Z:\\tmp\\build' 'Z:\\src\\packaging\\pidscope.spec'
    wineserver -w
    if [ -d /engine ]; then
        cp -r /engine /tmp/dist/pidscope/pidscope-engine
        echo \"engine: \$(wine /tmp/dist/pidscope/pidscope-engine/pidscope-engine.exe version 2>/dev/null)\"
        wineserver -w
    fi
    rm -rf /out/pidscope-windows /out/pidscope.exe
    cp -r /tmp/dist/pidscope /out/pidscope-windows
    chown -R $(id -u):$(id -g) /out/pidscope-windows
"
rm -f "$ROOT/dist/pidscope-windows.zip"
(cd "$ROOT/dist" && python3 -m zipfile -c pidscope-windows.zip pidscope-windows/)
ls -ld "$ROOT/dist/pidscope-windows" "$ROOT/dist/pidscope-windows.zip"
