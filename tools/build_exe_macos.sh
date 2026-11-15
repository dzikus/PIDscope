#!/bin/sh
# The macOS program in dist/pidscope-macos/ (pidscope with _internal/ beside it, pidscope-engine/ beside them) and
# the folder zipped, dist/pidscope-macos.zip. Runs ON a Mac with the Xcode command line tools and python.org's
# Python 3.13 (universal2). TARGET_ARCH: universal2 (the default: Intel and Apple silicon in one program), x86_64 or
# arm64. For universal2 the binary wheels (numpy, scipy, pyarrow) are each fused from their x86_64 and arm64 wheels
# by delocate-merge (PySide6 and PyInstaller come universal2) and the decoders compiled for both, from the revisions
# of the Linux build (packaging/linux/Dockerfile), its pins too (packaging/linux/requirements.txt).
# PIDSCOPE_BUILD_ENGINE: pidscope-ml's macOS release of the engine, its archive or folder (pidscope-ml-macos-
# universal2.tar.gz for universal2); unset or "none" builds without it.
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
PY=${PYTHON:-/usr/local/bin/python3.13}
ARCH=${TARGET_ARCH:-universal2}
ENGINE=${PIDSCOPE_BUILD_ENGINE:-none}
W=$ROOT/build/macos
REQ=$ROOT/packaging/linux/requirements.txt
mkdir -p "$W" "$ROOT/dist"
rev() { sed -n "s/^ARG $1=//p" "$ROOT/packaging/linux/Dockerfile"; }
# the decoders for macOS 11 on: cc targets the Mac it builds on otherwise, and a build on macOS 15 would not start on 14
case $ARCH in
    universal2) CF="-arch x86_64 -arch arm64 -mmacosx-version-min=11.0" ;;
    *) CF="-arch $ARCH -mmacosx-version-min=11.0" ;;
esac
N=$(sysctl -n hw.ncpu)

# the decoders, as the Linux image makes them
D=$W/decoders
mkdir -p "$D"
for d in bf inav; do
    if [ $d = bf ]; then
        url=https://github.com/betaflight/blackbox-tools.git
        r=$(rev BF_BLACKBOX_REV)
    else
        url=https://github.com/iNavFlight/blackbox-tools.git
        r=$(rev INAV_BLACKBOX_REV)
    fi
    [ -d "$W/bb-$d" ] || git clone -q "$url" "$W/bb-$d"
    # Betaflight's Makefile compiles at -O0 unless told (packaging/linux/Dockerfile says more); INAV's at -O3
    [ $d = bf ] && O=LTO_FLAGS=-O2 || O=
    (cd "$W/bb-$d" && git checkout -q --detach "$r" && rm -rf obj && make -s -j"$N" CC="cc $CF" $O obj/blackbox_decode)
done
cc $CF -o "$D/blackbox_decode" "$W"/bb-bf/obj/*.o -lm
cp "$W/bb-inav/obj/blackbox_decode" "$D/blackbox_decode_INAV"

V=$W/venv
[ -x "$V/bin/python" ] || "$PY" -m venv "$V"
"$V/bin/pip" install -q --upgrade pip
if [ "$ARCH" = universal2 ]; then
    WH=$W/wheels
    rm -rf "$WH"
    mkdir -p "$WH/x86_64" "$WH/arm64" "$WH/u2"
    "$V/bin/pip" install -q delocate
    PK=$(grep -E '^(numpy|scipy|pyarrow)==' "$REQ")
    PV=$("$V/bin/python" -c 'import sys; print(f"{sys.version_info[0]}{sys.version_info[1]}")')
    get() {
        # shellcheck disable=SC2086
        "$V/bin/pip" download -q --no-deps --only-binary=:all: --python-version "$PV" --implementation cp \
            --abi "cp$PV" $2 -d "$WH/$1" $PK
    }
    get x86_64 "$(for v in 10_13 10_14 10_15 11_0 12_0 13_0 14_0; do printf -- '--platform macosx_%s_x86_64 ' $v; done)"
    get arm64 "$(for v in 11_0 12_0 13_0 14_0; do printf -- '--platform macosx_%s_arm64 ' $v; done)"
    for f in "$WH"/x86_64/*.whl; do
        n=$(basename "$f" | cut -d- -f1)
        "$V/bin/delocate-merge" "$f" "$(ls "$WH"/arm64/"$n"-*.whl)" -w "$WH/u2"
    done
    "$V/bin/pip" install -q "$WH"/u2/*.whl
fi
"$V/bin/pip" install -q -r "$REQ"

PIDSCOPE_BUILD_DECODER=$D/blackbox_decode PIDSCOPE_BUILD_DECODER_INAV=$D/blackbox_decode_INAV \
    PIDSCOPE_TARGET_ARCH=$ARCH "$V/bin/python" -m PyInstaller --noconfirm --clean --log-level WARN \
    --distpath "$W/dist" --workpath "$W/work" "$ROOT/packaging/pidscope.spec"
OUT=$W/dist/pidscope
if [ "$ENGINE" != none ]; then
    cp -R "$(sh "$ROOT/tools/engine_dir.sh" "$ENGINE" "$W/engine")" "$OUT/pidscope-engine"
    echo "engine: $("$OUT/pidscope-engine/pidscope-engine" version)"
fi
for f in "$OUT/pidscope" "$OUT/_internal/bin/blackbox_decode" "$OUT/_internal/bin/blackbox_decode_INAV"; do
    echo "$(basename "$f"): $(lipo -archs "$f")"
done
rm -rf "$ROOT/dist/pidscope-macos" "$ROOT/dist/pidscope-macos.zip"
cp -R "$OUT" "$ROOT/dist/pidscope-macos"
(cd "$ROOT/dist" && ditto -c -k --keepParent pidscope-macos pidscope-macos.zip)
ls -l "$ROOT/dist/pidscope-macos.zip"
