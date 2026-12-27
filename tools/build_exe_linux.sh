#!/bin/sh
# The Linux executable in dist/pidscope, an AppImage of the program's folder, built in Ubuntu 22.04 so it runs on
# glibc 2.35 and newer (a build on this machine needs its own glibc). pidscope-ml's plant model and filter advisor go
# in as a program of their own, pidscope-engine/ beside the program: pidscope-ml's Linux x86_64 release of it, named
# by PIDSCOPE_BUILD_ENGINE (its archive or folder, tools/engine_dir.sh; unset or "none" leaves them out). Prints the
# newest glibc the bundle asks for. An AppImage mounts its files where the one-file executable unpacked all ~400 MB at
# every start. Where FUSE is missing (a bare container) it runs with APPIMAGE_EXTRACT_AND_RUN=1.
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
ENGINE=${PIDSCOPE_BUILD_ENGINE:-none}
IMAGE=pidscope-py-linux
docker build -t "$IMAGE" --build-context decoder="$ROOT/packaging/decoder" "$ROOT/packaging/linux"
mkdir -p "$ROOT/dist"
if [ "$ENGINE" = none ]; then EMOUNT=""; else EMOUNT="-v $(sh "$ROOT/tools/engine_dir.sh" "$ENGINE" "$ROOT/build/engine-linux"):/engine:ro"; fi
# shellcheck disable=SC2086
docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp $EMOUNT \
    -v "$ROOT:/src:ro" -v "$ROOT/dist:/out" "$IMAGE" sh -c '
    set -e
    /opt/venv/bin/python -m PyInstaller --noconfirm --clean --distpath /tmp/dist --workpath /tmp/build \
        /src/packaging/pidscope.spec
    D=/tmp/dist/pidscope
    if [ -d /engine ]; then
        cp -r /engine "$D/pidscope-engine"
        echo "engine: $("$D/pidscope-engine/pidscope-engine" version)"
    fi
    echo "newest glibc in the bundle:"
    /opt/venv/bin/python - <<EOF
import os, re, subprocess
worst = ("GLIBC_2.0", "")
for top, _, files in os.walk("$D"):
    for name in files:
        p = os.path.join(top, name)
        with open(p, "rb") as f:
            if f.read(4) != b"\x7fELF":
                continue
        out = subprocess.run(["objdump", "-T", p], capture_output=True, text=True).stdout
        vs = sorted(set(re.findall(r"GLIBC_2\.(\d+)", out)), key=int)
        if vs and int(vs[-1]) > int(worst[0].split(".")[1]):
            worst = ("GLIBC_2." + vs[-1], os.path.relpath(p, "$D"))
print(*worst)
EOF
    cp /opt/appimage/pidscope.desktop /src/src/pidscope/gui/pidscope.png "$D/"
    ln -s pidscope "$D/AppRun"
    rm -f /out/pidscope
    # zstd: unpacked fastest at every start of gzip, xz and zstd
    ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 /opt/appimage/appimagetool --no-appstream --comp zstd \
        --runtime-file /opt/appimage/runtime-x86_64 "$D" /out/pidscope
'
ls -l "$ROOT/dist/pidscope"
