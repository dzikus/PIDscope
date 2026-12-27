#!/bin/sh
# The blackbox decoders the program carries, blackbox_decode and blackbox_decode_INAV, into OUT: Betaflight's and
# INAV's blackbox-tools at the revisions below, with fast_fprintf.c as the writer of their CSV. One script for the
# three systems, so they carry the same decoders.
#   packaging/decoder/build.sh OUT
#   CC=x86_64-w64-mingw32-gcc EXE=.exe LIBS=-lws2_32 packaging/decoder/build.sh OUT
# CC: the compiler (cc). EXE: the programs' suffix. LIBS: what the link needs besides -lm. HARDEN: the flags a
# toolchain has to be told (Ubuntu's gcc and Apple's clang build with a stack protector and checked string calls by
# themselves, mingw with neither). WORK: where the sources are cloned and built (a temporary folder, removed after).
#
# The revisions: a log's header says how many fields a frame has and which place each well-known one takes, and the
# decoders took its word for it. A header with 600 field names, a field named gyroADC[100000] or a firmware line of
# 600 letters wrote outside their arrays. Each count and index is checked before it is used; a log that keeps within
# them decodes to the same CSV, byte for byte. Betaflight's checks them since 2026.12.1, INAV's on our branch.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=$1
CC=${CC:-cc}
EXE=${EXE:-}
LIBS=${LIBS:-}
HARDEN=${HARDEN:-}
# 2026.12.1, by its commit: a tag can be moved. Not an older one: a crafted log writes outside its arrays
# (GHSA-x595-mm9h-m2h8), and before 6c4303ad the frames after a flight-mode or disarm event were lost
BF_REV=113c9c91af89ee801345af5a2828280b81bd123d
# INAV's master cf74006c and the checks, sent there as iNavFlight/blackbox-tools#103: INAV's own once it is merged
INAV_REV=6fae12a8b5f8017498d6218513d4b100432a4ffe
N=$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 2)
if [ -z "${WORK:-}" ]; then
    WORK=$(mktemp -d)
    trap 'rm -rf "$WORK"' EXIT
fi
mkdir -p "$OUT" "$WORK"
# shellcheck disable=SC2086
$CC -O2 -Wall $HARDEN -c "$HERE/fast_fprintf.c" -o "$WORK/fast_fprintf.o"

# one NAME REPOSITORY REVISION PROGRAM FLAGS: FLAGS is where the Makefile's optimisation level goes
one() {
    [ -d "$WORK/$1" ] || git clone -q "$2" "$WORK/$1"
    # BLACKBOX_COMMIT: what INAV's decoder says it was built from ("-pidscope": with our CSV writer)
    (cd "$WORK/$1" && git checkout -q -f --detach "$3" && rm -rf obj &&
        LDFLAGS="$WORK/fast_fprintf.o $HARDEN" make -s -j"$N" CC="$CC" \
            BLACKBOX_COMMIT="$(git rev-parse --short=7 HEAD)-pidscope" \
            LTO_FLAGS="$5 -include $HERE/fast_fprintf.h $HARDEN" obj/blackbox_decode)
    # linked again here, with what this system's link needs
    # shellcheck disable=SC2086
    $CC $5 $HARDEN -o "$OUT/$4$EXE" "$WORK/$1"/obj/*.o "$WORK/fast_fprintf.o" -lm $LIBS
}

# Betaflight's Makefile says DEBUG = GDB and compiles at -O0 (INAV's builds at -O3 with link-time optimisation): -O2
# is 1.5 times faster, the decoder being most of opening a log, its output the same byte for byte on 995 sections of
# 290 logs
one bf https://github.com/betaflight/blackbox-tools.git "$BF_REV" blackbox_decode -O2
one inav https://github.com/dzikus/blackbox-tools.git "$INAV_REV" blackbox_decode_INAV '-flto -O3'
