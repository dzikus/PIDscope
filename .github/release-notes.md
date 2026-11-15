PIDscope rewritten in Python: a native program for Linux, Windows and macOS, without Octave or MATLAB. This is a
release candidate: please report what does not work in [Issues](https://github.com/dzikus/PIDscope/issues).

The documentation, in English and Polish: **https://pidscope.sternicz.uk**

| File | For |
|---|---|
| `pidscope` | Linux x86_64, an AppImage (glibc 2.35 or newer, Ubuntu 22.04 on): make it executable and run it. Without FUSE: `APPIMAGE_EXTRACT_AND_RUN=1 ./pidscope` |
| `pidscope-windows.zip` | Windows x86_64: unpack it and run `pidscope.exe`; it needs the `_internal` folder beside it |
| `pidscope-macos.zip` | macOS 14.4 (Sonoma) or newer, Intel and Apple silicon: unpack it, run `xattr -dr com.apple.quarantine pidscope-macos` once (the program is not signed by Apple), then `./pidscope-macos/pidscope` |
| `SHA256SUMS` | the files' checksums |

All three carry the blackbox decoders, and the filter advisor and plant model as a program of their own,
`pidscope-engine`, beside PIDscope, with a licence of its own (`LICENSE.md` in its folder).

The Octave version is on the `octave` branch; its releases, up to v26.10.0, are further down this page.
