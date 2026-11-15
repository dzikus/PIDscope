#!/bin/sh
# dist/pidscope-windows/pidscope.exe under Wine (the build image): the CLI on a log with the bundled decoder, then
# the window on Xvfb
# and a screenshot of it in OUT (default dist/). Wine lacks one colour-profile call Qt's windows platform makes, so
# the run swaps in packaging/windows/mscms_stub.c; Windows itself needs nothing of this.
#   tools/check_exe_windows.sh LOG [OUT]
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
LOG=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
OUT=$(cd "${2:-$ROOT/dist}" && pwd)
docker run --rm -v "$ROOT/dist:/app:ro" -v "$(dirname "$LOG"):/logs:ro" -v "$OUT:/out" \
    -v "$ROOT/packaging/windows:/pk:ro" -e LOGNAME_="$(basename "$LOG")" pidscope-py-windows sh -c '
    s=$(date +%s)
    wine /app/pidscope-windows/pidscope.exe analyze "Z:\\logs\\$LOGNAME_" --analyses flights,step > /tmp/o.json \
        2> /tmp/e.txt
    echo "analyze rc=$? in $(( $(date +%s) - s )) s"; head -c 200 /tmp/o.json; echo
    x86_64-w64-mingw32-gcc -shared -O2 -o "$WINEPREFIX/drive_c/windows/system32/mscms.dll" /pk/mscms_stub.c
    Xvfb :9 -screen 0 1600x1000x24 > /dev/null 2>&1 &
    sleep 2
    DISPLAY=:9 WINEDLLOVERRIDES="mscms=n" wine /app/pidscope-windows/pidscope.exe "Z:\\logs\\$LOGNAME_" > /tmp/x.txt \
        2>&1 &
    p=$!
    sleep 60
    DISPLAY=:9 import -window root /out/exe_windows.png
    kill $p 2> /dev/null || true
    wineserver -k || true
    grep -iE "unimplemented|Traceback|page fault|Error:" /tmp/x.txt | grep -v XDG_RUNTIME | head -5 || true
    chmod a+r /out/exe_windows.png
    echo "screenshot: exe_windows.png"
'
