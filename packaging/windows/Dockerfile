# The Windows build of pidscope, made on Linux: PyInstaller run by the Windows CPython (the nuget package) under
# Wine; the decoders cross-compiled with mingw, as packaging/decoder/build.sh makes them.
#   tools/build_exe_windows.sh
FROM debian:trixie-slim
ENV DEBIAN_FRONTEND=noninteractive
# WineHQ's stable Wine: Debian's 10.0 lacks ucrtbase's crealf, which numpy's Windows build calls on import
# fonts-noto-core: without fonts Wine draws with stand-ins about twice as wide as Windows' (the smoke test runs
# the window under Wine and measures text); Noto Sans is in the theme's font list and about as wide as Segoe UI,
# which Windows has (DejaVu, tried first, is wider than both)
RUN dpkg --add-architecture i386 && apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl gnupg unzip git make gcc-mingw-w64-x86-64 xvfb xauth imagemagick fonts-noto-core && \
    mkdir -pm755 /etc/apt/keyrings && \
    curl -fsSL https://dl.winehq.org/wine-builds/winehq.key | gpg --dearmor -o /etc/apt/keyrings/winehq-archive.key && \
    curl -fsSL https://dl.winehq.org/wine-builds/debian/dists/trixie/winehq-trixie.sources \
        -o /etc/apt/sources.list.d/winehq-trixie.sources && \
    apt-get update && apt-get install -y --install-recommends winehq-stable && \
    rm -rf /var/lib/apt/lists/*

# the full CPython for Windows, as nuget ships it (a plain folder, no installer to drive under Wine)
# 3.14: under Wine 3.15 cannot import calendar (Wine's strftime rejects %OB, which 3.15 uses for standalone month
# names), so neither pip nor the program would start here
ARG PYTHON_VERSION=3.14.10
ENV WINEPREFIX=/opt/wine WINEDEBUG=-all WINEARCH=win64
RUN curl -fsSL "https://www.nuget.org/api/v2/package/python/${PYTHON_VERSION}" -o /tmp/python.zip && \
    mkdir -p /tmp/py && unzip -q /tmp/python.zip -d /tmp/py && mv /tmp/py/tools /opt/winpy && rm -rf /tmp/py /tmp/python.zip && \
    wineboot --init && wineserver -w && \
    wine /opt/winpy/python.exe -m ensurepip && wineserver -w
COPY requirements.txt /tmp/requirements.txt
RUN wine /opt/winpy/python.exe -m pip install --no-warn-script-location -r 'Z:\tmp\requirements.txt' && wineserver -w
# Qt6Core needs the icuuc.dll of Windows' System32, which Wine lacks: a stand-in there, for the build only
COPY icuuc_stub.c /tmp/icuuc_stub.c
RUN x86_64-w64-mingw32-gcc -shared -O2 -o "$WINEPREFIX/drive_c/windows/system32/icuuc.dll" /tmp/icuuc_stub.c && \
    wine /opt/winpy/python.exe -c "import PySide6.QtWidgets, pyqtgraph; print('Qt loads')" && wineserver -w
# The decoders: packaging/decoder, which tools/build_exe_windows.sh gives the build as its "decoder" context; its
# build.sh says what they are made from. mingw has to be told to build with a stack protector and checked string
# calls (this GCC has no Control Flow Guard); -static, or the protector's libssp-0.dll would have to go out beside
# them. After Python, so a change to them leaves the layers above as they are
COPY --from=decoder . /opt/decoder
RUN CC=x86_64-w64-mingw32-gcc EXE=.exe LIBS='-lws2_32 -static' HARDEN='-fstack-protector-strong -D_FORTIFY_SOURCE=2' \
        sh /opt/decoder/build.sh /opt/decoders
ENV PIDSCOPE_BUILD_DECODER='Z:\opt\decoders\blackbox_decode.exe' \
    PIDSCOPE_BUILD_DECODER_INAV='Z:\opt\decoders\blackbox_decode_INAV.exe'
