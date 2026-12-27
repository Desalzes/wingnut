#include "stripe.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static uint32_t w[4096], x[64];
static wn_group ref[64], out[64];

static void check(void) {
    int expect[2] = {0};
    int status = wn_pack(w, x, ref);
    for (unsigned g = 0; g < 64; ++g) {
        assert(ref[g].x == x[g] && !ref[g].zero);
        for (unsigned r = 0; r < 256; ++r) {
            unsigned b = ((unsigned char *)w)[64*r+g], y = 0;
            for (unsigned j = 0; j < 4; ++j) {
                unsigned t = (b >> (2*j)) & 3;
                expect[(g/16)%2] |= t == 3;
                y |= (t & 1) << j;
                y |= (t >> 1) << (4+j);
            }
            assert(ref[g].mask[r] == y);
        }
    }
    assert(status == (expect[0] | expect[1]));
    for (unsigned first = 0; first < 2; ++first) {
        memset(out, 0xa5, sizeof out);
        assert(pack_stripe(w, x, out, first) == expect[first]);
        for (unsigned g = 0; g < 64; ++g) {
            if ((g/16)%2 == first) {
                assert(!memcmp(ref+g, out+g, sizeof *out));
            } else {
                for (unsigned j = 0; j < sizeof *out; ++j)
                    assert(((unsigned char *)(out+g))[j] == 0xa5);
            }
        }
        assert(pack_stripe(w, x, out, 1-first) == expect[1-first]);
        assert(!memcmp(ref, out, sizeof out));
    }
}

int main(void) {
    unsigned char *b = (unsigned char *)w;
    for (unsigned i = 0; i < 64; ++i)
        x[i] = 0x807fff00u ^ (0x01010101u*i);
    check();
    for (unsigned i = 0; i < sizeof w; ++i)
        b[i] = (unsigned char)(i/64 + 13*(i%64));
    check(); /* All 256 bytes in each group. */
    for (unsigned i = 0; i < sizeof w; ++i) {
        unsigned n = (i*31 + i/64)%81, y = 0;
        for (unsigned j = 0; j < 4; ++j, n /= 3)
            y |= (n%3) << (2*j);
        b[i] = (unsigned char)y;
    }
    check(); /* A nonuniform, legal matrix. */
    /* Includes first byte low trit on hart 0 and last byte high trit on hart 1. */
    for (unsigned g = 0; g < 64; ++g) {
        for (unsigned j = 0; j < 4; ++j) {
            unsigned i = 64*((g & 1) ? 255 : 0) + g;
            unsigned char save = b[i];
            b[i] |= (unsigned char)(3u << (2*j));
            check();
            b[i] = save;
        }
    }
    puts("259 native cases passed in both orders");
}
