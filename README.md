# PIDscope

Blackbox log analyser for FPV quads: step response, noise and filters, a filter advisor that proposes concrete
settings, and an autotune. It runs natively on Linux, Windows and macOS, without Octave or MATLAB.

The documentation, in English and Polish, has a page for every tab and tuning recipes step by step:
**https://pidscope.sternicz.uk**

## Supporting PIDscope

PIDscope is free. It will always be free. There is no paywall, no "PRO" tier, no subscription: every feature is in
the download, at no cost. The program is GPL-3.0; only its filter advisor and plant model, `pidscope-engine`, are not
open source: free for noncommercial use, under a licence of their own.

That said - if you find PIDscope useful and want to buy me a coffee, you can do so here. There is absolutely no
obligation. I built this because I needed it and because the community deserves an open tool - not because I'm
looking to monetize your hobby.

<a href="https://www.buymeacoffee.com/dzikus" target="_blank"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png" alt="Buy Me A Coffee" style="height: 60px !important;width: 217px !important;" ></a>

## Download

The [Releases](https://github.com/dzikus/PIDscope/releases) page has:

- **Linux**: `pidscope`, an AppImage for any distribution with glibc 2.35 or newer (Ubuntu 22.04 on). Make it
  executable and run it. Without FUSE: `APPIMAGE_EXTRACT_AND_RUN=1 ./pidscope`.
- **Windows**: `pidscope-windows.zip`. Unpack it and run `pidscope.exe`; it needs the `_internal` folder beside it.
- **macOS**: `pidscope-macos.zip`, one program for Intel and Apple silicon, macOS 14.4 (Sonoma) or newer. Unpack it,
  run `xattr -dr com.apple.quarantine pidscope-macos` once (the program is not signed by Apple, and macOS stops a
  downloaded one that is not), then `./pidscope-macos/pidscope`.

All three carry the blackbox decoders, and the filter advisor and plant model as a program of their own,
`pidscope-engine`, beside PIDscope. It is not part of this source and has a licence of its own (`LICENSE.md` and
`THIRD-PARTY-NOTICES.md` in its folder).

## What it shows

Open a log: each flight in it is listed on the left, and every tab fills in from the highlighted one. Tick other
flights to compare them.

| Tab | What it is for |
|---|---|
| Log | the flight's traces: gyro, setpoint, PID terms, motors, throttle; zoom and pick the part to analyse |
| Filters | the gyro and D-term filters as the log sets them, editable: magnitude, delay and phase, the RPM and dynamic notches; Copy CLI writes what you changed as Betaflight commands |
| Autotune | PID gains from a chirp flight, or from ordinary flying with the plant model |
| Chirp | the frequency response measured from a chirp test flight |
| Step response | how each axis follows a step, flight against flight |
| Spectra | gyro, D-term and PID error noise spectra |
| Freq x Throttle | noise against throttle: where resonances and motor lines sit |
| Spectrogram | noise over time, with the motor lines and the dynamic notches |
| PID error | how well each axis tracks the sticks |
| Stats | flight statistics: sticks, throttle, motors |
| Motors | motor outputs and their noise |
| Test signal | a logged signal run through the filters set in the Filters tab: its spectrum and trace before and after |
| Setup | the log's header: every setting the flight was flown with |

### The filter advisor

Below the flight list, the advisor checks the highlighted flight against tuning rules and what the log measures in a
steady hover, and lists the changes to try, one at a time. A change with values has an Apply button: its values go into
the Filters tab, the fields they change turn yellow, and Copy CLI writes them. Notes come after the changes, each with
a button to the tab where you can see what the advisor found; a change it holds until another one is done says what
it waits for. Pick your prop size above the list, since no log records it.

## Supported logs

Betaflight, Emuflight, Rotorflight and KISS (`.bbl .bfl .txt .btfl`), INAV, ArduPilot DataFlash (`.bin`) and
QuickSilver (`.json`).

## Run from source

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[gui]'
.venv/bin/pidscope gui LOG.bbl
```

`blackbox_decode` (and `blackbox_decode_INAV` for INAV logs) must be on the PATH, or named by `PIDSCOPE_DECODER` /
`PIDSCOPE_DECODER_INAV`. The filter advisor and the plant model need `pidscope-engine` from a release, named by
`PIDSCOPE_ENGINE`; without it everything else works.

From the command line:

```bash
.venv/bin/pidscope analyze LOG.bbl                          # flights, step response, autotune as JSON
.venv/bin/pidscope analyze LOG.bbl --preset NORMAL --flight 2 --trim 5 60
```

## Build the executables

```bash
tools/build_exe_linux.sh      # dist/pidscope, an AppImage built in Ubuntu 22.04 (Docker)
tools/build_exe_windows.sh    # dist/pidscope-windows.zip, built under Wine (Docker)
tools/build_exe_macos.sh      # dist/pidscope-macos.zip, universal2, on a Mac (Xcode tools, python.org Python 3.13)
```

`PIDSCOPE_BUILD_ENGINE` names a `pidscope-engine` folder (or its archive) to put beside the program; without it the
program is built without the filter advisor and the plant model.

GitHub Actions (`.github/workflows/build.yml`) runs the tests on every push and pull request, and builds all three on
a `v*` tag or a manual run. A tag's build goes up as a draft release. The engine release it takes is named in
`packaging/engine-release`, and reading it needs the `ENGINE_TOKEN` secret.

## Tests

```bash
.venv/bin/pip install -e '.[gui,dev]'
.venv/bin/python -m pytest -q -n 4      # about 5 minutes; each worker takes up to 1.5 GB
.venv/bin/ruff check src tests tools packaging
```

## The Octave version

The earlier PIDscope for GNU Octave, with its releases up to v26.10.1, is kept in the
[`octave`](https://github.com/dzikus/PIDscope/tree/octave) branch.

## License

GNU General Public License v3, see [LICENSE](LICENSE) and [NOTICE](NOTICE).
