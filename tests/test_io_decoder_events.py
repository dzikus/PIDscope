"""The Betaflight decoder on a real log with flight-mode or disarm events. A decoder that does not read those events'
values (blackbox-tools before 6c4303ad) loses the P frames after each one until the next I frame and says so as loop
iterations it could not read. PIDSCOPE_EVENT_LOG names such a log; without it, or without a decoder, skipped."""
import os
import shutil
import subprocess

import pytest

from pidscope.io import decode

LOG = os.environ.get('PIDSCOPE_EVENT_LOG', '')


@pytest.mark.skipif(not os.path.isfile(LOG), reason='PIDSCOPE_EVENT_LOG names no log')
def test_decoder_keeps_the_frames_after_flight_mode_events(tmp_path):
    dec = decode.find_decoder()
    if not (os.path.isfile(dec) or shutil.which(dec)):
        pytest.skip('no blackbox_decode')
    shutil.copy(LOG, tmp_path)
    r = subprocess.run([dec, os.path.basename(LOG)], cwd=tmp_path, capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stderr[-500:]
    lost = [ln for ln in r.stderr.splitlines() if 'loop iterations unreadable' in ln]
    assert not lost, f'{dec} lost frames: {lost[0]}'
