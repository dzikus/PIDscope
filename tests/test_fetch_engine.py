"""The engine a build takes (tools/fetch_engine.sh): the release packaging/engine-release names is checked against
the sums kept beside it, packaging/engine-sha256, which only a commit here changes. Checked against the SHA256SUMS of
its own release alone, an archive swapped there with its sums passed. Another release (a run by hand that names one)
has only its own sums to be checked against."""
import hashlib
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
ASSET = 'pidscope-ml-linux-x86_64.tar.gz'
GH = '''#!/bin/sh
# gh release download TAG -R REPO -p ASSET -p SHA256SUMS -D DIR --clobber: what the release "holds" is in $RELEASE
while [ $# -gt 0 ]; do [ "$1" = -D ] && D=$2; shift; done
cp "$RELEASE"/* "$D"/
'''

pytestmark = pytest.mark.skipif(os.name == 'nt' or not shutil.which('shasum'), reason='needs sh and shasum')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fetch(tmp_path, pinned, in_release, sums_in_release=None, release=None):
    """The script in a tree of its own: packaging/engine-release naming v1 with the sums of `pinned`, a release that
    holds `in_release` as the asset (and its own SHA256SUMS of it, or sums_in_release)."""
    tree = tmp_path / 'tree'
    (tree / 'tools').mkdir(parents=True)
    (tree / 'packaging').mkdir()
    shutil.copy(ROOT / 'tools' / 'fetch_engine.sh', tree / 'tools')
    (tree / 'packaging' / 'engine-release').write_text('v1\n')
    (tree / 'packaging' / 'engine-sha256').write_text(f'{sha(pinned)}  {ASSET}\n')
    rel = tmp_path / 'release'
    rel.mkdir()
    (rel / ASSET).write_bytes(in_release)
    (rel / 'SHA256SUMS').write_text(f'{sums_in_release or sha(in_release)}  {ASSET}\n')
    bin_ = tmp_path / 'bin'
    bin_.mkdir()
    (bin_ / 'gh').write_text(GH)
    (bin_ / 'gh').chmod(0o755)
    env = dict(os.environ, PATH=f'{bin_}{os.pathsep}{os.environ["PATH"]}', RELEASE=str(rel))
    env.pop('ENGINE_RELEASE', None)
    if release:
        env['ENGINE_RELEASE'] = release
    return subprocess.run(['sh', tree / 'tools' / 'fetch_engine.sh', ASSET], capture_output=True, text=True, env=env)


def test_the_pinned_engine_is_taken(tmp_path):
    r = fetch(tmp_path, b'engine', b'engine')
    assert r.returncode == 0, r.stderr
    assert Path(r.stdout.strip()).read_bytes() == b'engine' and '/v1/' in r.stdout


def test_an_archive_swapped_in_the_release_with_its_sums_is_refused(tmp_path):
    r = fetch(tmp_path, b'engine', b'another program')
    assert r.returncode != 0 and not r.stdout.strip(), r.stdout


def test_another_release_is_checked_against_its_own_sums(tmp_path):
    assert fetch(tmp_path, b'engine', b'next engine', release='v2').returncode == 0
    r = fetch(tmp_path / 'damaged', b'engine', b'next engine', sums_in_release=sha(b'engine'), release='v2')
    assert r.returncode != 0 and not r.stdout.strip()


def test_this_tree_has_the_sums_of_the_engine_it_names():
    sums = dict(reversed(line.split()) for line in (ROOT / 'packaging' / 'engine-sha256').read_text().splitlines())
    for asset in (ASSET, 'pidscope-ml-windows-x86_64.zip', 'pidscope-ml-macos-universal2.tar.gz'):
        assert len(sums[asset]) == 64 and int(sums[asset], 16) >= 0, asset
