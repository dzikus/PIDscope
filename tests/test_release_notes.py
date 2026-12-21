"""The release's text: the version's own changes from CHANGELOG.md, no release without them."""
import subprocess
from pathlib import Path

import pytest

import pidscope

SCRIPT = Path(__file__).parents[1] / 'tools' / 'release_notes.sh'


def notes(tag):
    return subprocess.run(['sh', SCRIPT, tag], capture_output=True, text=True)


def test_this_version_has_its_changes():
    r = notes('v' + pidscope.__version__)
    assert r.returncode == 0, r.stderr
    assert r.stdout.startswith("## What's changed\n\n")
    assert '\n---\n' in r.stdout and 'pidscope-windows.zip' in r.stdout


def test_each_release_shows_its_own_changes_alone():
    a, b = (notes(t).stdout.split('\n---\n')[0] for t in ('v26.12.1', 'v26.12.2'))
    assert 'first release' in a and 'first release' not in b
    assert 'disarm' in b and 'disarm' not in a
    assert notes('v26.12.2-rc1').stdout == notes('v26.12.2').stdout


@pytest.mark.parametrize('tag', ['v26.12', 'v99.1.1'])
def test_no_changes_no_release(tag):
    r = notes(tag)
    assert r.returncode != 0 and not r.stdout and 'CHANGELOG.md' in r.stderr
