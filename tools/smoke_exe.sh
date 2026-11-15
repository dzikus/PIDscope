#!/bin/sh
# The window's smoke test (pidscope smoke) inside the packaged programs, on their real platform plugins:
#   Linux:   dist/pidscope in a bare ubuntu:22.04 (only the GL libraries every desktop has), X server Xvfb (xcb); the
#            AppImage unpacked as it runs, there being no FUSE in a container
#   Windows: dist/pidscope-windows/pidscope.exe under Wine (the build image), Xvfb, Qt's windows platform (with the
#            mscms stand-in)
# Screenshots of each tab and each open list go to OUT/linux and OUT/windows.
#   tools/smoke_exe.sh LOG [OUT]
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd)
LOGDIR=$(cd "$(dirname "$1")" && pwd)
LOGNAME_=$(basename "$1")
OUT=$(mkdir -p "${2:-$ROOT/dist/smoke}" && cd "${2:-$ROOT/dist/smoke}" && pwd)
mkdir -p "$OUT/linux" "$OUT/windows"
echo "== Linux (ubuntu:22.04, xcb)"
docker run --rm -v "$ROOT/dist:/app:ro" -v "$LOGDIR:/logs:ro" -v "$OUT/linux:/out" -e LOGNAME_="$LOGNAME_" \
    ubuntu:22.04 sh -c '
    apt-get update -qq > /dev/null && apt-get install -y -qq libgl1 libegl1 xvfb > /dev/null 2>&1
    Xvfb :9 -screen 0 1920x1200x24 > /dev/null 2>&1 &
    sleep 2
    DISPLAY=:9 QT_QPA_PLATFORM=xcb APPIMAGE_EXTRACT_AND_RUN=1 /app/pidscope smoke "/logs/$LOGNAME_" /out 2>/tmp/err.txt
    rc=$?
    grep -iE "Traceback|Error" /tmp/err.txt | head -5
    chmod -R a+rw /out
    exit $rc'
echo "linux smoke rc=$?"
echo "== Windows (Wine, windows platform)"
docker run --rm -v "$ROOT/dist:/app:ro" -v "$LOGDIR:/logs:ro" -v "$OUT/windows:/out" -v "$ROOT/packaging/windows:/pk:ro" \
    -e LOGNAME_="$LOGNAME_" pidscope-py-windows sh -c '
    x86_64-w64-mingw32-gcc -shared -O2 -o "$WINEPREFIX/drive_c/windows/system32/mscms.dll" /pk/mscms_stub.c
    Xvfb :9 -screen 0 1920x1200x24 > /dev/null 2>&1 &
    sleep 2
    DISPLAY=:9 WINEDLLOVERRIDES="mscms=n" QT_QPA_PLATFORM=windows wine /app/pidscope-windows/pidscope.exe smoke \
        "Z:\\logs\\$LOGNAME_" "Z:\\out" 2>/tmp/err.txt
    rc=$?
    grep -iE "Traceback|unimplemented|page fault" /tmp/err.txt | head -5
    wineserver -k 2>/dev/null
    chmod -R a+rw /out
    exit $rc'
echo "windows smoke rc=$?"
