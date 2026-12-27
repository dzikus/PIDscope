# Changelog

## 26.12.6

- Security: a log made to do harm could make the log decoders write outside their memory. They now check what a log's header says before they use it.
- Security: PIDscope opened a picture named in a log's header. A log's text is now shown as plain text.
- An open log takes a third to two thirds less memory, and logs open faster.
- INAV: logs with all nine optional sensor fields open properly. Nearly all of their frames were lost before.
- A log without any flight data now says so, instead of "'time_us_'".

## 26.12.5

- A double click on a plot shows it over the whole window. Another double click or Escape brings the window back.
- The version is always in sight: in the side bar, under an enlarged plot and in the window's title.
- Autotune: on logs from Betaflight 4.2 to 4.4 the phase margin came out 2° to 5° too low. It is right now.
- Chirp tab: a log without a chirp no longer shows a response made from other debug data.
- Step response: the xcorr latency stays empty when the flight has no steps to measure it on.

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
