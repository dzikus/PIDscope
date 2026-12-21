#ifndef FAST_FPRINTF_H
#define FAST_FPRINTF_H
#include <math.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int fast_fprintf(FILE *file, const char *format, ...) __attribute__((format(printf, 2, 3)));
int fast_fclose(FILE *file);

#ifndef FAST_FPRINTF_IMPL
#define fprintf fast_fprintf
#define fclose fast_fclose
#endif
#endif
