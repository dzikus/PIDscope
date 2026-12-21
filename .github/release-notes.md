The documentation, in English and Polish: **https://pidscope.sternicz.uk**

| File | For |
|---|---|
| `pidscope` | Linux x86_64, an AppImage (glibc 2.35 or newer, Ubuntu 22.04 on): make it executable and run it. Without FUSE: `APPIMAGE_EXTRACT_AND_RUN=1 ./pidscope` |
| `pidscope-windows.zip` | Windows x86_64: unpack it and run `pidscope.exe`; it needs the `_internal` folder beside it. Or install PIDscope from the [Microsoft Store](https://apps.microsoft.com/detail/9P4XG5CCKBF4) |
| `pidscope-macos.zip` | macOS 14.4 (Sonoma) or newer, Intel and Apple silicon: unpack it, run `xattr -dr com.apple.quarantine pidscope-macos` once (the program is not signed by Apple), then `./pidscope-macos/pidscope` |
| `SHA256SUMS` | the files' checksums |
