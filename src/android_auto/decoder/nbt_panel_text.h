/* UTF-8 overlay text over the bundled bitmap font. SPDX-License-Identifier: GPL-3.0-only */
#ifndef NBT_PANEL_TEXT_H
#define NBT_PANEL_TEXT_H

#include "nbt_panel_font.h"

/* Keep the legacy single-byte degree sign and the twelve icon codes. */
static int panel_glyph(const char** text)
{
    const unsigned char* p = (const unsigned char*)*text;
    unsigned c = *p++;
    if (c >= 0xc2 && c <= 0xef) {
        const int n = c < 0xe0 ? 1 : 2;
        c &= n == 1 ? 0x1f : 0x0f;
        for (int i = 0; i < n; ++i) {
            if ((*p & 0xc0) != 0x80) {
                *text = (const char*)p;
                return '?' - 32;
            }
            c = (c << 6) | (*p++ & 0x3f);
        }
    }
    *text = (const char*)p;
    for (int i = 0; panel_chinese_codes[i]; ++i)
        if (c == panel_chinese_codes[i])
            return 108 + i;
    return c >= 32 && c <= 126 ? c - 32 : c == 0xb0 ? 95 : c >= 1 && c <= 12 ? 95 + c : '?' - 32;
}

static int panel_width(const char* text)
{
    int width = 0;
    while (*text)
        width += panel_glyphs[panel_glyph(&text)].advance;
    return width;
}

#endif
