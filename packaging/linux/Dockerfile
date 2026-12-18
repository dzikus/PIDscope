# The Linux build of pidscope: Ubuntu 22.04 (glibc 2.35), so the executable runs there and on anything newer; a
# standalone CPython from uv; the decoders compiled from the same revisions as the Octave AppImage's.
#   tools/build_exe_linux.sh
# 0.13.6: a uv that offers CPython 3.14.10
FROM ghcr.io/astral-sh/uv:0.13.6 AS uv

FROM ubuntu:22.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential git ca-certificates binutils \
        libglib2.0-0 libfontconfig1 libfreetype6 libdbus-1-3 libxkbcommon0 libxkbcommon-x11-0 libegl1 libgl1 \
        libx11-xcb1 libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 \
        libxcb-shape0 libxcb-xinerama0 libxcb-xkb1 libwayland-client0 libwayland-cursor0 libwayland-egl1 \
    && rm -rf /var/lib/apt/lists/*

# 1ceaf145 reads the values of the flight-mode and disarm events: before 6c4303ad the frames after each one were lost
# until the next I frame
ARG BF_BLACKBOX_REV=1ceaf145fdbb279e44936747210e4f94a716730f
ARG INAV_BLACKBOX_REV=v9.0.0
# Betaflight's Makefile says DEBUG = GDB and compiles at -O0 (INAV's builds at -O3): LTO_FLAGS=-O2 is where its
# optimisation level goes. The decoder is most of opening a log, and 1.5 times faster so (a 22 MB log 7.1 -> 4.8 s),
# its output the same byte for byte on 995 sections of 290 logs
RUN mkdir -p /opt/decoders && \
    git clone https://github.com/betaflight/blackbox-tools.git /tmp/bb-bf && \
    cd /tmp/bb-bf && git checkout --detach ${BF_BLACKBOX_REV} && \
    make -j"$(nproc)" LTO_FLAGS=-O2 obj/blackbox_decode && \
    gcc -o /opt/decoders/blackbox_decode obj/*.o -lm && \
    cd / && rm -rf /tmp/bb-bf && \
    git clone https://github.com/iNavFlight/blackbox-tools.git /tmp/bb-inav && \
    cd /tmp/bb-inav && git checkout --detach ${INAV_BLACKBOX_REV} && \
    make -j"$(nproc)" obj/blackbox_decode && \
    cp obj/blackbox_decode /opt/decoders/blackbox_decode_INAV && \
    cd / && rm -rf /tmp/bb-inav

COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/python
# 3.14, not 3.15: the Windows build runs under Wine, where 3.15 cannot import calendar (Wine's strftime rejects
# the %OB its standalone month names use); one Python on both
RUN uv python install 3.14.10 && uv venv -p 3.14.10 /opt/venv
COPY requirements.txt /tmp/requirements.txt
RUN uv pip install -p /opt/venv/bin/python -r /tmp/requirements.txt
ENV PIDSCOPE_BUILD_DECODER=/opt/decoders/blackbox_decode \
    PIDSCOPE_BUILD_DECODER_INAV=/opt/decoders/blackbox_decode_INAV
# The AppImage the program's folder is packed into: appimagetool 1.9.1 and the static type2 runtime of 2025-11-08,
# which needs no libfuse2 on the user's machine (fusermount only, which desktops have); their last releases that are
# not "continuous", checked against their checksums
ADD --chmod=755 --checksum=sha256:ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0 \
    https://github.com/AppImage/appimagetool/releases/download/1.9.1/appimagetool-x86_64.AppImage \
    /opt/appimage/appimagetool
ADD --chmod=644 --checksum=sha256:2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d \
    https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-x86_64 /opt/appimage/runtime-x86_64
# appimagetool asks for file(1)
RUN apt-get update && apt-get install -y --no-install-recommends file && rm -rf /var/lib/apt/lists/*
COPY pidscope.desktop /opt/appimage/
