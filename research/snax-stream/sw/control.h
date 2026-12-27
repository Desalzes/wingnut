/* EXP-070. Only WN_MODE and WN_STATUS belong to the tile wrapper. */
#pragma once

#include <stdint.h>
#include "streamer_csr_addr_map.h"

#define WN_MODE 973
#define WN_STATUS 974

_Static_assert(BASE_PTR_READER_0_LOW == 960 && BASE_PTR_READER_0_HIGH == 961 &&
               S_STRIDE_READER_0_0 == 962 && T_BOUND_READER_0_0 == 963 &&
               T_STRIDE_READER_0_0 == 964 && BASE_PTR_WRITER_0_LOW == 965 &&
               BASE_PTR_WRITER_0_HIGH == 966 && S_STRIDE_WRITER_0_0 == 967 &&
               T_BOUND_WRITER_0_0 == 968 && T_STRIDE_WRITER_0_0 == 969 &&
               STREAMER_START_CSR == 970 && STREAMER_BUSY_CSR == 971 &&
               STREAMER_PERFORMANCE_COUNTER_CSR == 972, "wrong streamer map");

/* Only DONE may vary after acceptance. Reject ERROR, reserved bits,
 * a wrong mode or loss of ACCEPTED even if DONE is set. */
static inline int wn_valid_status(uint32_t mode, uint32_t status) {
    return mode <= 1 && (status & ~2u) == (1u | (mode << 3));
}
