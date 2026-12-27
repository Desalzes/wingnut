/* Offline host check. Use the same C functions as the application. */
#include <stdio.h>
#include "control.h"
#include "pack.h"

static uint32_t weights[4096], x[64];
static wn_group packed[64];

int main(void) {
    for (unsigned mode = 0; mode < 3; mode++) {
        for (unsigned status = 0; status < 32; status++) {
            int ok = (!mode && (status == 1 || status == 3)) ||
                     (mode == 1 && (status == 9 || status == 11));
            if (wn_valid_status(mode, status) != ok)
                return 1;
        }
    }
    for (unsigned b = 0; b < 256; b++) {
        int bad = 0;
        unsigned expected = 0;
        for (unsigned j = 0; j < 4; j++) {
            unsigned t = (b >> (2*j)) & 3;
            bad |= t == 3;
            if (t == 1)
                expected |= 1u << j;
            if (t == 2)
                expected |= 16u << j;
        }
        for (unsigned lane = 0; lane < 4; lane++) {
            weights[4095] = b << (8*lane);
            if (wn_pack(weights, x, packed) != bad)
                return 2;
            if (!bad && packed[60+lane].mask[255] != expected)
                return 3;
        }
    }
    if (fread(weights, 1, sizeof(weights), stdin) != sizeof(weights) ||
        fread(x, 1, sizeof(x), stdin) != sizeof(x) || fgetc(stdin) != EOF)
        return 4;
    if (wn_pack(weights, x, packed))
        return 5;
    return fwrite(packed, 1, sizeof(packed), stdout) != sizeof(packed);
}
