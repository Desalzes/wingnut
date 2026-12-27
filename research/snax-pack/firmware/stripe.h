/* EXP-073. Each hart writes exactly half the groups after input retirement. */
#pragma once
#include "pack.h"

static inline uint32_t scatter(uint32_t w, wn_group *p, unsigned r) {
    uint32_t masks = wn_masks(w);
    p[0].mask[r] = (unsigned char)masks;
    p[1].mask[r] = (unsigned char)(masks >> 8);
    p[2].mask[r] = (unsigned char)(masks >> 16);
    p[3].mask[r] = (unsigned char)(masks >> 24);
    return w & (w >> 1);
}

/* Precondition: hart is 0 or 1 and the three arrays are disjoint. */
static inline int pack_stripe(const uint32_t *restrict weights, const uint32_t *restrict x,
                wn_group *restrict packed, unsigned hart) {
    uint32_t bad = 0;
    for (unsigned start = 16 * hart; start < 64; start += 32) {
        for (unsigned g = start; g < start + 16; g += 4) {
            wn_group *p = packed + g;
            for (unsigned j = 0; j < 4; ++j) {
                p[j].x = x[g+j];
                p[j].zero = 0;
            }
            for (unsigned r = 0; r < 256; r += 4) {
                const uint32_t *v = weights + 16*r + g/4;
                uint32_t a = v[0], b = v[16];
                bad |= scatter(a, p, r);
                uint32_t c = v[32];
                bad |= scatter(b, p, r+1);
                uint32_t d = v[48];
                bad |= scatter(c, p, r+2);
                bad |= scatter(d, p, r+3);
            }
        }
    }
    return (bad & 0x55555555u) != 0;
}
