# Changelog

## 26.12.4

- Log tab: the mouse wheel zooms the time alone, on all four plots, and zooming out over any plot goes back to the whole flight.
- Chirp tab: zooming out stops at the measured frequencies.
- Windows: logs open much faster. A 30 MB log that took 18 to 24 s to analyse now takes 7 s.
- Windows: the text has the same letter shapes and widths as on Linux.
- Windows: PIDscope is in the [Microsoft Store](https://apps.microsoft.com/detail/9P4XG5CCKBF4), signed by Microsoft.

## 26.12.2

Betaflight logs: the frames after a flight mode change or a disarm are no longer dropped until the next full frame, and logs that made the decoder hang now open in about a second.

## 26.12.1

The first release of PIDscope in Python: a native program for Linux, Windows and macOS, without Octave or MATLAB. It has the filter advisor (the Advice card) and Autotune from a chirp flight or from ordinary flying.
