/* EXP-070. The input, output records and RV32 loads are little endian. */
#pragma once

#include <stddef.h>
#include <stdint.h>

#if __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__
#error "EXP-070 requires little-endian words"
#endif

typedef struct {
    uint32_t x;
    uint32_t zero;
    unsigned char mask[256];
} wn_group;

_Static_assert(sizeof(wn_group) == 264 && offsetof(wn_group, mask) == 8,
               "incorrect group stride or header size");

/* Convert four adjacent groups of a row in parallel. In each byte, exchange
 * bits 1:2 and 5:6, then the middle two pairs. Even bits become the positive
 * nibble, odd bits the negative nibble. No bit crosses a byte boundary. */
static inline uint32_t wn_masks(uint32_t word) {
    uint32_t swap = (word ^ (word >> 1)) & 0x22222222u;
    word ^= swap ^ (swap << 1);
    swap = (word ^ (word >> 2)) & 0x0c0c0c0cu;
    return word ^ swap ^ (swap << 2);
}

/* All three arrays are disjoint and naturally aligned. Visit every input,
 * including on an illegal code. The caller must not launch on failure. */
static int wn_pack(const uint32_t *restrict weights, const uint32_t *restrict x,
                   wn_group *restrict packed) {
    uint32_t bad = 0;
    for (unsigned g = 0; g < 64; g += 4) {
        for (unsigned k = g; k < g + 4; k++) {
            packed[k].x = x[k];
            packed[k].zero = 0;
        }
        for (unsigned r = 0; r < 256; r++) {
            uint32_t w = weights[16*r + g/4];
            bad |= w & (w >> 1);
            uint32_t m = wn_masks(w);
            packed[g].mask[r] = (unsigned char)m;
            packed[g+1].mask[r] = (unsigned char)(m >> 8);
            packed[g+2].mask[r] = (unsigned char)(m >> 16);
            packed[g+3].mask[r] = (unsigned char)(m >> 24);
        }
    }
    return (bad & 0x55555555u) != 0;
}
