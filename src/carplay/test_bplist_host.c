/* nbt_carplay host test: the binary property list encoder and decoder (cp_bplist.c).
 * SPDX-License-Identifier: GPL-3.0-only
 * Copyright (C) 2026 Valentin Radu
 *
 *   gcc -std=gnu99 -Wall -Wextra -Isrc/carplay src/carplay/test_bplist_host.c src/carplay/cp_bplist.c -o test_bplist
 *   ./test_bplist        (exit 0 = every check passed)
 *
 * Strings outside ASCII round trip as UTF-16BE, also 4-byte UTF-8 (an emoji in an iPhone's name: a surrogate pair);
 * a hand-made UTF-16 surrogate pair decodes to 4-byte UTF-8; a count larger than the data and a plist whose shared
 * references expand without end are refused instead of read.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "cp_bplist.h"

static int g_failed;

static void check(const char* what, int ok)
{
    printf("%s %s\n", ok ? "ok  " : "FAIL", what);
    if (!ok)
        g_failed = 1;
}

/* name -> plist -> decoded name */
static void round_trip(const char* what, const char* name)
{
    struct bp* d = bp_dict();
    struct bp* back;
    unsigned char* enc;
    unsigned n = 0;
    const char* t;
    bp_set(d, "name", bp_str(name));
    enc = bp_encode(d, &n);
    back = enc ? bp_decode(enc, n) : 0;
    t = back ? bp_text(back, "name") : 0;
    check(what, t && !strcmp(t, name));
    bp_free(back);
    free(enc);
    bp_free(d);
}

/* a plist of one top object from its object bytes and offsets (1-byte offsets and references) */
static struct bp* decode_objects(const unsigned char* objs, unsigned n, const unsigned char* offsets, unsigned count)
{
    unsigned char b[512];
    unsigned at = 0, i;
    memcpy(b, "bplist00", 8);
    at = 8;
    memcpy(b + at, objs, n);
    at += n;
    {
        const unsigned table = at;
        for (i = 0; i < count; ++i)
            b[at++] = (unsigned char)(8 + offsets[i]);
        memset(b + at, 0, 32);
        b[at + 6] = 1;                      /* offset size */
        b[at + 7] = 1;                      /* reference size */
        b[at + 15] = (unsigned char)count;  /* object count */
        b[at + 23] = 0;                     /* top object */
        b[at + 31] = (unsigned char)table;  /* offset table start */
        at += 32;
    }
    return bp_decode(b, at);
}

int main(void)
{
    round_trip("ASCII name", "iPhone");
    round_trip("2-byte UTF-8 (\xc3\xa9)", "Andr\xc3\xa9's iPhone");
    round_trip("3-byte UTF-8 (\xe2\x82\xac)", "\xe2\x82\xac iPhone");
    round_trip("4-byte UTF-8 (an emoji)", "Valentin\xf0\x9f\x9a\x97 iPhone");
    round_trip("two emoji in a row", "\xf0\x9f\x98\x80\xf0\x9f\x9a\x97");
    {   /* UTF-16BE "a" + U+1F697 (d83d de97) -> "a" + f0 9f 9a 97 */
        static const unsigned char objs[] = {0x63, 0x00, 0x61, 0xd8, 0x3d, 0xde, 0x97};
        static const unsigned char offs[] = {0};
        struct bp* v = decode_objects(objs, sizeof(objs), offs, 1);
        check("UTF-16 surrogate pair -> 4-byte UTF-8", v && v->type == BP_STR && v->n == 5 &&
                                                          !memcmp(v->s, "a\xf0\x9f\x9a\x97", 5));
        bp_free(v);
    }
    {   /* data object whose 8-byte count says 2^32 - 1: refused, not read */
        static const unsigned char objs[] = {0x4f, 0x13, 0, 0, 0, 0, 0xff, 0xff, 0xff, 0xff, 1, 2, 3};
        static const unsigned char offs[] = {0};
        struct bp* v = decode_objects(objs, sizeof(objs), offs, 1);
        check("a count larger than the data is refused", v == 0);
        bp_free(v);
    }
    {   /* 40 arrays, each referencing the next one twice: 2^40 objects once expanded; refused by the budget */
        unsigned char objs[200], offs[64];
        unsigned i, at = 0;
        struct bp* v;
        for (i = 0; i < 40; ++i) {
            offs[i] = (unsigned char)at;
            objs[at++] = 0xa2;
            objs[at++] = (unsigned char)(i + 1);
            objs[at++] = (unsigned char)(i + 1);
        }
        offs[40] = (unsigned char)at;
        objs[at++] = 0x08;   /* false, the last one */
        v = decode_objects(objs, at, offs, 41);
        check("shared references that expand without end are refused", v == 0);
        bp_free(v);
    }
    printf("%s\n", g_failed ? "FAILED" : "all passed");
    return g_failed;
}
