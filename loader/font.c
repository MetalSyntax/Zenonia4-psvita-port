/*
 * font.c -- ver font.h. Rasterizador stb_truetype para el puente GFA.
 *
 * Notas de fidelidad con android.graphics.Paint:
 *  - setTextSize(px) es el tamano EM en pixeles -> stbtt_ScaleForMappingEmToPixels
 *    (NO ScaleForPixelHeight, que usa ascent-descent y da glifos mas chicos).
 *  - Sin kerning (Paint tampoco lo aplica por default en drawText simple).
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

#define STB_TRUETYPE_IMPLEMENTATION
#define STBTT_STATIC
#include "../lib/stb/stb_truetype.h"

#include "font.h"

extern void game_log(const char *fmt, ...);

static unsigned char *font_blob = NULL;
static stbtt_fontinfo font_info;
static int font_ok = 0;

int gfa_font_init(const char *path) {
    if (font_ok) return 1;

    FILE *f = fopen(path, "rb");
    if (!f) {
        game_log("[FONT] no se pudo abrir %s\n", path);
        return 0;
    }
    fseek(f, 0, SEEK_END);
    long size = ftell(f);
    fseek(f, 0, SEEK_SET);
    font_blob = (unsigned char *) malloc(size);
    if (!font_blob) { fclose(f); return 0; }
    fread(font_blob, 1, size, f);
    fclose(f);

    if (!stbtt_InitFont(&font_info, font_blob,
                        stbtt_GetFontOffsetForIndex(font_blob, 0))) {
        game_log("[FONT] stbtt_InitFont fallo para %s\n", path);
        free(font_blob);
        font_blob = NULL;
        return 0;
    }
    font_ok = 1;
    game_log("[FONT] %s cargada (%ld bytes)\n", path, size);
    return 1;
}

int gfa_font_ready(void) {
    return font_ok;
}

static float px_scale(float px) {
    return stbtt_ScaleForMappingEmToPixels(&font_info, px);
}

int gfa_font_ascent(float px) {
    if (!font_ok) return (int) px;
    int a, d, lg;
    stbtt_GetFontVMetrics(&font_info, &a, &d, &lg);
    return (int) ceilf(a * px_scale(px));
}

int gfa_font_descent(float px) {
    if (!font_ok) return 0;
    int a, d, lg;
    stbtt_GetFontVMetrics(&font_info, &a, &d, &lg);
    return (int) ceilf(-d * px_scale(px)); // d es negativo en stb
}

/* Accented Latin letters (Spanish/Portuguese translation packs): font.ttf has
 * none, so they are composed from the font's own glyphs -- base letter + mark
 * (acute/grave = the apostrophe sheared, since its '`' is empty; circumflex
 * '^', tilde '~', diaeresis two '.', cedilla ',', all scaled down). Table over
 * U+00C0..U+00DF; U+00E0..FF = same, lowercase. Only drawn when the engine
 * fills its glyph cache, so no per-frame cost. */
static const char acc_base[] = "AAAAA..CEEEEIIII.NOOOOO..UUUUY..";
static const char acc_mark[] = "ga^~:..,ga^:ga^:.~ga^~:..ga^:a..";

/* Base letter of an accented codepoint (0 if cp is not one) and its mark. */
static uint32_t accent_split(uint32_t cp, char *mark) {
    if (cp < 0xC0 || cp > 0xFF || acc_base[cp & 0x1F] == '.') return 0;
    *mark = acc_mark[cp & 0x1F];
    return (uint32_t) acc_base[cp & 0x1F] + (cp >= 0xE0 ? 0x20 : 0);
}

float gfa_font_advance(float px, uint32_t cp) {
    if (!font_ok) return px * 0.6f;
    char mark;
    uint32_t base = accent_split(cp, &mark);
    if (base) cp = base;
    int adv, lsb;
    int g = stbtt_FindGlyphIndex(&font_info, (int) cp);
    if (g == 0 && cp != ' ') {
        // Glifo ausente: caja del ancho de un espacio ideografico aproximado
        stbtt_GetCodepointHMetrics(&font_info, 0x3000, &adv, &lsb);
        if (adv == 0) stbtt_GetCodepointHMetrics(&font_info, 'M', &adv, &lsb);
    } else {
        stbtt_GetGlyphHMetrics(&font_info, g, &adv, &lsb);
    }
    return adv * px_scale(px);
}

float gfa_font_text_width(float px, const uint32_t *cps, int n) {
    float w = 0.0f;
    for (int i = 0; i < n; i++)
        w += gfa_font_advance(px, cps[i]);
    return w;
}

int gfa_font_break_text(float px, const uint32_t *cps, int n, float max_width) {
    float w = 0.0f;
    int i;
    for (i = 0; i < n; i++) {
        w += gfa_font_advance(px, cps[i]);
        if (w > max_width) break;
    }
    return i;
}

typedef struct { uint32_t *buf; int bw, bh; uint32_t a, r, g, b; } canvas_t;

/* Blits a coverage bitmap at (x0, y0), rows from row0; each row shifted right
 * by (bottom distance * shear) px (italic-style slant for the acute/grave). */
static void blit_gray(const canvas_t *c, const unsigned char *gray, int gw, int gh,
                      int row0, float shear, int x0, int y0) {
    for (int y = row0; y < gh; y++) {
        int dy = y0 + y;
        if (dy < 0 || dy >= c->bh) continue;
        int sx = (int) floorf((gh - 1 - y) * shear + 0.5f);
        for (int x = 0; x < gw; x++) {
            int dx = x0 + x + sx;
            if (dx < 0 || dx >= c->bw) continue;
            uint32_t cov = gray[y * gw + x];
            if (!cov) continue;
            uint32_t a = cov * c->a / 255;
            uint32_t old = c->buf[dy * c->bw + dx];
            if (a >= old >> 24) {
                // Premultiplicado, igual que un Bitmap ARGB_8888 dibujado con
                // Canvas: el motor usa solo A para el char cache; RGB queda
                // para el camino de blit directo (CGxFontAndroid::DrawFont).
                c->buf[dy * c->bw + dx] = (a << 24) | ((c->r * a / 255) << 16) |
                                          ((c->g * a / 255) << 8) | (c->b * a / 255);
            }
        }
    }
}

/* Draws the mark of an accented letter whose base bitmap box is (bx, by, bwid).
 * Upper-case marks are smaller so they stay inside the line box. */
static void draw_mark(const canvas_t *c, float scale, char mark, int upper,
                      int bx, int by, int bwid, int baseline) {
    static const struct { char mark, glyph; float lower, upper, shear; } marks[] = {
        { 'a', '\'', 0.80f, 0.70f, 0.7f }, { 'g', '\'', 0.80f, 0.70f, -0.7f },
        { '^', '^', 0.55f, 0.50f, 0 },     { '~', '~', 0.80f, 0.70f, 0 },
        { ':', '.', 1.00f, 0.90f, 0 },     { ',', ',', 0.90f, 0.80f, 0 },
    };
    int k = 0;
    while (k < 5 && marks[k].mark != mark) k++;
    float ms = scale * (upper ? marks[k].upper : marks[k].lower), sh = marks[k].shear;
    int w, h, xo, yo;
    unsigned char *m = stbtt_GetCodepointBitmap(&font_info, ms, ms, marks[k].glyph, &w, &h, &xo, &yo);
    if (!m) return;
    int cx = bx + bwid / 2, top = by - !upper - h;
    int x = cx - (w + (int) (h * (sh < 0 ? -sh : sh))) / 2 - (sh < 0 ? (int) (h * sh) : 0);
    if (mark == ',')
        blit_gray(c, m, w, h, 0, 0, cx - w / 2, baseline - 1);
    else if (mark == ':') {
        int d = bwid / 4 > w ? bwid / 4 : w;
        blit_gray(c, m, w, h, 0, 0, cx - d - w / 2 + 1, top);
        blit_gray(c, m, w, h, 0, 0, cx + d - w / 2, top);
    } else
        blit_gray(c, m, w, h, 0, sh, x, top);
    stbtt_FreeBitmap(m, NULL);
}

float gfa_font_draw_line(float px, const uint32_t *cps, int n,
                         uint32_t *buf, int bw, int bh,
                         float pen_x, float baseline_y, uint32_t color) {
    if (!font_ok || !buf) return 0.0f;

    float scale = px_scale(px);
    float start_x = pen_x;
    canvas_t c = { buf, bw, bh, (color >> 24) & 0xff, (color >> 16) & 0xff,
                   (color >> 8) & 0xff, color & 0xff };
    if (c.a == 0) c.a = 255; // el motor a veces manda 0x00RRGGBB

    for (int i = 0; i < n; i++) {
        char mark = 0;
        uint32_t base = accent_split(cps[i], &mark);
        int g = stbtt_FindGlyphIndex(&font_info, (int) (base ? base : cps[i]));
        int adv, lsb;
        if (g != 0) {
            stbtt_GetGlyphHMetrics(&font_info, g, &adv, &lsb);
            int gw, gh, xoff, yoff, upper = base && base < 'a';
            // Upper-case accented: base drawn at 78% so the mark fits the glyph
            // cache cell (only text-size px tall, baseline near the bottom).
            float bs = upper ? scale * 0.78f : scale;
            unsigned char *gray = stbtt_GetGlyphBitmap(&font_info, bs, bs,
                                                       g, &gw, &gh, &xoff, &yoff);
            if (gray) {
                int gx0 = (int) (pen_x + 0.5f) + xoff + (upper ? (int) (adv * (scale - bs) / 2) : 0);
                int gy0 = (int) (baseline_y + 0.5f) + yoff;
                int row0 = 0;
                if (base == 'i') { // dotless i: skip the dot and the gap under it
                    int y = 0, blank = 0;
                    for (; y < gh; y++) {
                        int any = 0;
                        for (int x = 0; x < gw; x++) any |= gray[y * gw + x];
                        if (!any && y > 0) blank = 1;
                        else if (any && blank) break;
                    }
                    row0 = y < gh ? y : 0;
                }
                blit_gray(&c, gray, gw, gh, row0, 0.0f, gx0, gy0);
                if (base)
                    draw_mark(&c, scale, mark, upper, gx0, gy0 + row0, gw,
                              (int) (baseline_y + 0.5f));
                stbtt_FreeBitmap(gray, NULL);
            }
            pen_x += adv * scale;
        } else {
            pen_x += gfa_font_advance(px, cps[i]);
        }
    }
    return pen_x - start_x;
}
