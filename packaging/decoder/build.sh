#!/bin/sh
# The blackbox decoders the program carries, blackbox_decode and blackbox_decode_INAV, into OUT: Betaflight's and
# INAV's blackbox-tools at the revisions below, each with its patch (betaflight.patch, inav.patch) and with
# fast_fprintf.c as the writer of their CSV. One script for the three systems, so they carry the same decoders.
#   packaging/decoder/build.sh OUT
#   CC=x86_64-w64-mingw32-gcc EXE=.exe LIBS=-lws2_32 packaging/decoder/build.sh OUT
# CC: the compiler (cc). EXE: the programs' suffix. LIBS: what the link needs besides -lm. HARDEN: the flags a
# toolchain has to be told (Ubuntu's gcc and Apple's clang build with a stack protector and checked string calls by
# themselves, mingw with neither). WORK: where the sources are cloned and built (a temporary folder, removed after).
#
# The patches: a log's header says how many fields a frame has and which place each well-known one takes, and the
# decoders took its word for it. A header with 600 field names, a field named gyroADC[100000] or a firmware line of
# 600 letters wrote outside their arrays. Each count and index is checked before it is used; a log that keeps within
# them decodes to the same CSV, byte for byte.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=$1
CC=${CC:-cc}
EXE=${EXE:-}
LIBS=${LIBS:-}
HARDEN=${HARDEN:-}
# 1ceaf145 reads the values of the flight-mode and disarm events: before 6c4303ad the frames after each one were lost
# until the next I frame
BF_REV=1ceaf145fdbb279e44936747210e4f94a716730f
# v9.0.0, by its commit: a tag can be moved
INAV_REV=1918a752851d99beb092bb2f3a2e7ba16ccb86db
N=$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 2)
if [ -z "${WORK:-}" ]; then
    WORK=$(mktemp -d)
    trap 'rm -rf "$WORK"' EXIT
fi
mkdir -p "$OUT" "$WORK"
# shellcheck disable=SC2086
$CC -O2 -Wall $HARDEN -c "$HERE/fast_fprintf.c" -o "$WORK/fast_fprintf.o"

# one NAME REPOSITORY REVISION PATCH PROGRAM FLAGS: FLAGS is where the Makefile's optimisation level goes
one() {
    [ -d "$WORK/$1" ] || git clone -q "$2" "$WORK/$1"
    # BLACKBOX_COMMIT: what INAV's decoder says it was built from (its Makefile says "unknown" of a patched tree)
    (cd "$WORK/$1" && git checkout -q -f --detach "$3" && git apply --whitespace=nowarn "$HERE/$4" && rm -rf obj &&
        LDFLAGS="$WORK/fast_fprintf.o $HARDEN" make -s -j"$N" CC="$CC" \
            BLACKBOX_COMMIT="$(git rev-parse --short=7 HEAD)-pidscope" \
            LTO_FLAGS="$6 -include $HERE/fast_fprintf.h $HARDEN" obj/blackbox_decode)
    # linked again here, with what this system's link needs
    # shellcheck disable=SC2086
    $CC $6 $HARDEN -o "$OUT/$5$EXE" "$WORK/$1"/obj/*.o "$WORK/fast_fprintf.o" -lm $LIBS
}

# Betaflight's Makefile says DEBUG = GDB and compiles at -O0 (INAV's builds at -O3 with link-time optimisation): -O2
# is 1.5 times faster, the decoder being most of opening a log, its output the same byte for byte on 995 sections of
# 290 logs
one bf https://github.com/betaflight/blackbox-tools.git "$BF_REV" betaflight.patch blackbox_decode -O2
one inav https://github.com/iNavFlight/blackbox-tools.git "$INAV_REV" inav.patch blackbox_decode_INAV '-flto -O3'
