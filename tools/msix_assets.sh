#!/bin/sh
# The MSIX package's images, packaging/msix/assets/, from packaging/pidscope.svg: the Start menu and taskbar take
# Square44x44Logo, the Start tile Square150x150Logo, the installer StoreLogo. Each at the scales Windows asks for
# (resources.pri, made by tools/build_msix.ps1, picks one); the targetsize ones are the taskbar's and the file
# list's, unplated so Windows draws no tile colour behind them. Run again when the icon changes.
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
SVG=$ROOT/packaging/pidscope.svg
OUT=$ROOT/packaging/msix/assets
mkdir -p "$OUT"
png() { inkscape "$SVG" -w "$2" -h "$2" -o "$OUT/$1.png" >/dev/null 2>&1; }
for s in 100 200 400; do
    png "Square44x44Logo.scale-$s" $((44 * s / 100))
    png "Square150x150Logo.scale-$s" $((150 * s / 100))
    png "StoreLogo.scale-$s" $((50 * s / 100))
done
for t in 16 24 32 48 256; do
    png "Square44x44Logo.targetsize-$t" "$t"
    cp "$OUT/Square44x44Logo.targetsize-$t.png" "$OUT/Square44x44Logo.targetsize-${t}_altform-unplated.png"
done
ls "$OUT"
