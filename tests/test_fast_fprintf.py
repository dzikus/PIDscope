"""The CSV writer of the Windows decoders (packaging/windows/fast_fprintf.c) prints what the C library prints."""
import shutil
import subprocess
from pathlib import Path

import pytest

SRC = Path(__file__).parents[1] / 'packaging' / 'windows'
CC = shutil.which('cc') or shutil.which('gcc')
C = r'''
#define FAST_FPRINTF_IMPL
#include "fast_fprintf.h"
#include <inttypes.h>

static uint64_t s = 88172645463325252ull;
static uint64_t rnd(void) { s ^= s << 13; s ^= s >> 7; s ^= s << 17; return s; }
#define BOTH(...) (fast_fprintf(a, __VA_ARGS__), fprintf(b, __VA_ARGS__))

int main(int argc, char **argv)
{
    FILE *a = fopen(argv[1], "wb"), *b = fopen(argv[2], "wb"), *c = fopen(argv[3], "wb");
    static char longer[6000];
    const double odd[] = {0.0, -0.0, -0.001, 0.005, 0.125, -2.5, 999999.995, 1e9, 1e300, INFINITY, -INFINITY};

    memset(longer, 'x', sizeof(longer) - 1);
    for (int i = 0; argc == 4 && i < 200000; i++) {
        int64_t q = (int64_t) rnd() >> (rnd() % 64);
        int d = (int) rnd() >> (rnd() % 32);
        double x = (double) q / (double) (rnd() % 4096 + 1), y = odd[rnd() % 11];
        BOTH("%" PRId64 ", %" PRIu64 ", ", q, (uint64_t) q);
        BOTH("%3d, %3u, %d.%07u, %.01u, ", d, (unsigned) d, d, (unsigned) d % 10000000, (unsigned) d % 10);
        BOTH("%.2f, %.1f, %.3f, %.6f, ", x, d / 100.0, d / 100.0, x);
        BOTH("%.2f, %.1f, %.2f, %.3f, ", d / 8.0, -d / 8.0, y, y);
        BOTH("%s%c%%%5s\n", "ACRO|ARM", 'x', "ab");
        if (i % 1000 == 0) {
            fast_fprintf(c, "%d\n", i);
            BOTH("%s\n", longer);
        }
    }
    fast_fclose(c);
    fast_fclose(a);
    fclose(b);
    return 0;
}
'''


@pytest.mark.skipif(CC is None, reason='no C compiler')
def test_the_decoders_writer_prints_what_fprintf_prints(tmp_path):
    (tmp_path / 't.c').write_text(C)
    exe = tmp_path / 't'
    subprocess.run([CC, '-O2', '-Wall', '-I', SRC, '-o', exe, tmp_path / 't.c', SRC / 'fast_fprintf.c', '-lm'],
                   check=True)
    ours, libc, other = (tmp_path / n for n in ('ours', 'libc', 'other'))
    subprocess.run([exe, ours, libc, other], check=True)
    assert libc.stat().st_size > 20e6
    assert ours.read_bytes() == libc.read_bytes()
    assert other.read_text().split() == [str(i) for i in range(0, 200000, 1000)]
