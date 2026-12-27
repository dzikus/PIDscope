"""The decoders on headers that lie about their fields. A log's header says how many fields a frame has and which
place each well-known one takes; the decoders as their projects ship them take its word for it and write outside
their arrays (a crash at best). The ones the program carries check each (Betaflight's since blackbox-tools
2026.12.1, INAV's on the branch packaging/decoder/build.sh names) and end such a log by themselves. Without a
decoder, skipped."""
import os
import shutil
import subprocess

import pytest

from pidscope.io import decode

HEAD = ['H Product:Blackbox flight data recorder by Nicholas Sherlock', 'H Data version:2', 'H I interval:32',
        'H P interval:1/1']
NAMES = ['loopIteration', 'time', 'axisP[0]', 'gyroADC[0]', 'motor[0]']
FIRMWARE = 'H Firmware revision:Betaflight 4.5.1 (77d01ba3b) STM32F405'


def header(names=NAMES, firmware=FIRMWARE, frame='I'):
    n = len(names)
    return '\n'.join(HEAD + [firmware, f'H Field {frame} name:' + ','.join(names),
                             f'H Field {frame} signed:' + ','.join(['0'] * n),
                             f'H Field {frame} predictor:' + ','.join(['0'] * n),
                             f'H Field {frame} encoding:' + ','.join(['1'] * n)]) + '\n'


def named(index):
    return [f'gyroADC[{index}]' if n == 'gyroADC[0]' else n for n in NAMES]


LIES = {
    'a field index far past its array': header(named(100000)),
    'a field index before its array': header(named(-100000)),
    'an axis index past the three axes': header([n.replace('axisP[0]', 'axisP[7]') for n in NAMES]),
    'more field names than a frame holds': header(NAMES + [f'x{k}' for k in range(600)]),
    'a firmware line longer than its buffer': header(firmware='H Firmware revision:Betaflight ' + 'A' * 600),
    'a firmware line without a version': header(firmware='H Firmware revision:Betaflight'),
    'a GPS field index past its array': header() + 'H Field G name:time,GPS_coord[90000]\n',
}


def run(dec, text, tmp_path, inav):
    log = tmp_path / 'lie.bbl'
    log.write_bytes(text.encode('latin-1'))
    # as the program calls each: the INAV decoder writes beside its input
    cmd = [dec, str(log)] if inav else [dec, '--output-dir', str(tmp_path), str(log)]
    return subprocess.run(cmd, capture_output=True, timeout=120)


@pytest.mark.parametrize('inav', [False, True], ids=['betaflight', 'inav'])
@pytest.mark.parametrize('lie', list(LIES))
def test_decoder_ends_by_itself_on_a_header_that_lies(tmp_path, lie, inav):
    dec = decode.find_decoder(inav)
    if not (os.path.isfile(dec) or shutil.which(dec)):
        pytest.skip('no blackbox_decode')
    r = run(dec, LIES[lie], tmp_path, inav)
    rc = r.returncode
    # a decoder that cannot start here (built for a newer glibc) ends with 1 as well
    assert b'Decoding log' in r.stdout + r.stderr, f'{dec} did not run: {(r.stdout + r.stderr)[-200:]}'
    # a signal on Linux and macOS; on Windows an exception's code (0xC0000005, ...), exit(-1) being 0xFFFFFFFF
    assert rc >= 0 and not 0xC0000000 <= rc < 0xFFFFFFFF, f'{dec} crashed on {lie}: {rc}'
