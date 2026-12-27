"""Reading logs: decoder, CSV, header, one flight readied for the tools."""
import functools
import os
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor

from . import ardupilot
from . import decode as _decode
from .flight import Flight, read_flight, ready


class Flights(list):
    """The flights read from a log, and the sections the decoder hung or failed on and left out (a damaged log)."""

    def __init__(self, flights=(), gave_up=()):
        super().__init__(flights)
        self.gave_up = list(gave_up)


def is_inav(log):
    """The INAV decoder for INAV logs (Octave asks the user to pick the firmware; the header tells)."""
    # the firmware line lies up to 3.5 KB into INAV 9's header and further with each version: past the 4 KB read
    # before, an INAV log would have gone to the Betaflight decoder
    with open(log, 'rb') as f:
        head = f.read(65536)
    return b'Firmware revision:INAV' in head or b'Firmware version:INAV' in head


def load_log(log, sel=None, inav=None, decoder=None, every_column=False):
    """Every section of a blackbox log (or the 1-based sections in sel) as Flights; [] when nothing decodes.
    every_column: the decoder's columns no tool reads too (flight.UNREAD)."""
    log = os.fspath(log)
    if log.lower().endswith('.bin'):
        # ArduPilot DataFlash: read directly, one flight
        T, si, lograte = ardupilot.convert(*ardupilot.read(log))
        return [ready(T, si, name=os.path.basename(log), lograte=lograte, is_ardupilot=True)]
    if inav is None:
        inav = is_inav(log)
    work = tempfile.mkdtemp(prefix='pidscope_')
    try:
        r = _decode.decode(log, work, decoder=decoder, inav=inav, sel=sel)
        # the sections' CSVs read side by side: the CSV parser and most of numpy let go of the GIL (3.3 s to 2.1 s for
        # a three-flight 30 MB log, with pandas' parser then)
        read = functools.partial(read_flight, every_column=True) if every_column else read_flight
        with ThreadPoolExecutor(max(1, min(len(r.csv), os.cpu_count() or 1))) as pool:
            flights = list(pool.map(lambda c: read(c, r.header or log), r.csv))
        for k, L in enumerate(flights, 1):
            L.index = k
        return Flights(flights, r.gave_up)
    finally:
        shutil.rmtree(work, ignore_errors=True)


__all__ = ['Flight', 'Flights', 'load_log', 'read_flight', 'is_inav']
