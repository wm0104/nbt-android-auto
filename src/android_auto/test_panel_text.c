/* Host regression check for the decoder's UTF-8 bitmap text. SPDX-License-Identifier: GPL-3.0-only */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "decoder/nbt_panel_text.h"

static void check_glyph(const char* text, int expected)
{
    const char* p = text;
    assert(panel_glyph(&p) == expected);
    assert(*p == 0);
}

int main(void)
{
    check_glyph("A", 'A' - 32);
    check_glyph("\xb0", 95);
    check_glyph("°", 95);
    for (int i = 1; i <= 12; ++i) {
        const char icon[] = {(char)i, 0};
        check_glyph(icon, 95 + i);
    }
    check_glyph("\xe8", '?' - 32);
    check_glyph("\xe8\xbd", '?' - 32);
    const char* labels[] = {"行程信息", "车辆", "行程", "媒体音量", "通话音量", "音量", "60 帧/秒", "1:25 时", "25 分"};
    for (unsigned i = 0; i < sizeof(labels) / sizeof(labels[0]); ++i) {
        const char* p = labels[i];
        while (*p) {
            const int glyph = panel_glyph(&p);
            assert(glyph != '?' - 32);
            assert((unsigned)glyph < sizeof(panel_glyphs) / sizeof(panel_glyphs[0]));
        }
    }
    for (unsigned i = 108; i < sizeof(panel_glyphs) / sizeof(panel_glyphs[0]); ++i) {
        const unsigned begin = panel_glyphs[i].offset;
        const unsigned end = begin + panel_glyphs[i].width * PANEL_FONT_HEIGHT;
        assert(end <= sizeof(panel_bits));
        unsigned coverage = 0;
        for (unsigned j = begin; j < end; ++j)
            coverage += panel_bits[j];
        assert(coverage > 0);
    }
    assert(panel_width("60 帧/秒") <= 96);
    assert(panel_width("行程信息") < 256 - 24);
    puts("Chinese overlay glyphs, UTF-8, legacy icons, degree signs and text widths passed.");
    return 0;
}
