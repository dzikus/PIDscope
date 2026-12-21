#define FAST_FPRINTF_IMPL
#include "fast_fprintf.h"

#define ROOM 4096
static char held[1 << 20];
static size_t used;
static FILE *target;

static void flush_held(void)
{
    if (target && used)
        fwrite(held, 1, used, target);
    used = 0;
}

static char *put_digits(char *p, uint64_t v, int least)
{
    char d[24];
    int n = 0;

    do {
        d[n++] = '0' + v % 10;
        v /= 10;
    } while (v);
    while (n < least && n < (int) sizeof(d))
        d[n++] = '0';
    while (n)
        *p++ = d[--n];
    return p;
}

/* the end of the text, or NULL for what it leaves to the C library */
static char *put(char *p, const char *f, va_list ap)
{
    static const double tens[] = {1, 10, 100, 1000, 10000, 100000, 1000000};
    char *end = p + ROOM - 64;

    for (; *f; f++) {
        int width = 0, prec = -1, wide = 0;
        char *from = p;

        if (p >= end)
            return NULL;
        if (*f != '%') {
            *p++ = *f;
            continue;
        }
        f++;
        if (*f == '0')
            return NULL;
        while (*f >= '0' && *f <= '9')
            width = width * 10 + *f++ - '0';
        if (*f == '.')
            for (prec = 0, f++; *f >= '0' && *f <= '9'; f++)
                prec = prec * 10 + *f - '0';
        if (width > 20 || prec > 20)
            return NULL;
        if (!strncmp(f, "I64", 3)) {
            wide = 1;
            f += 3;
        } else if (!strncmp(f, "ll", 2)) {
            wide = 1;
            f += 2;
        } else if (*f == 'l') {
            wide = sizeof(long) == 8;
            f++;
        }

        if (*f == 'd') {
            int64_t v = wide ? va_arg(ap, int64_t) : va_arg(ap, int);
            if (v < 0)
                *p++ = '-';
            p = put_digits(p, v < 0 ? 0 - (uint64_t) v : (uint64_t) v, prec);
        } else if (*f == 'u') {
            p = put_digits(p, wide ? va_arg(ap, uint64_t) : va_arg(ap, unsigned), prec);
        } else if (*f == 'f' && prec >= 0 && prec <= 6) {
            double v = va_arg(ap, double), a = fabs(v) * tens[prec], whole = floor(a);
            uint64_t n;
            /* too near a tie to tell which way the C library rounds */
            if (!(a < 1e9) || fabs(a - whole - 0.5) < 1e-5)
                return NULL;
            n = (uint64_t) (a + 0.5);
            if (signbit(v))
                *p++ = '-';
            p = put_digits(p, n / (uint64_t) tens[prec], 1);
            if (prec) {
                *p++ = '.';
                p = put_digits(p, n % (uint64_t) tens[prec], prec);
            }
        } else if (*f == 's' && prec < 0) {
            const char *s = va_arg(ap, const char *);
            size_t n = strlen(s);
            if (n >= (size_t) (end - p))
                return NULL;
            memcpy(p, s, n);
            p += n;
        } else if (*f == 'c') {
            *p++ = (char) va_arg(ap, int);
        } else {
            return NULL;
        }
        if (p - from < width) {
            size_t pad = width - (p - from);
            memmove(from + pad, from, p - from);
            memset(from, ' ', pad);
            p += pad;
        }
    }
    return p;
}

int fast_fprintf(FILE *file, const char *format, ...)
{
    va_list ap;
    char *p;
    int n;

    if (file == stdout || file == stderr) {
        va_start(ap, format);
        n = vfprintf(file, format, ap);
        va_end(ap);
        return n;
    }
    if (!target)
        atexit(flush_held);
    if (file != target || used > sizeof(held) - ROOM) {
        flush_held();
        target = file;
    }
    va_start(ap, format);
    p = put(held + used, format, ap);
    va_end(ap);
    if (p) {
        n = (int) (p - held - used);
        used += n;
        return n;
    }
    flush_held();
    va_start(ap, format);
    n = vfprintf(file, format, ap);
    va_end(ap);
    return n;
}

int fast_fclose(FILE *file)
{
    if (file == target) {
        flush_held();
        target = NULL;
    }
    return fclose(file);
}
