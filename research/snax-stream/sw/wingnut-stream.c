/* EXP-070, two-hart bare-metal job. The simulated host owns the external
 * regions. Validation of the final image belongs outside this timed path. */
#include "snrt.h"
#include "control.h"
#include "pack.h"

#define DESCRIPTOR 0x81000000u
#define COMPLETION 0x81000040u
#define HOST_W 0x81001000u
#define HOST_X 0x81005000u
#define HOST_Y 0x81006000u
#define W 0x10000000u
#define X 0x10004000u
#define PACKED 0x10004100u
#define Y 0x10008300u
#define END 0x10008b00u

_Static_assert(sizeof(uintptr_t) == 4 && SNRT_CLUSTER_CORE_NUM == 2 &&
               SNRT_CLUSTER_DM_CORE_NUM == 1 && SNRT_BASE_HARTID == 0 &&
               SNRT_TCDM_START_ADDR == W && SNRT_TCDM_SIZE == 131072,
               "unexpected cluster layout");
_Static_assert(X-W == 16384 && PACKED-X == 256 && Y-PACKED == 64*sizeof(wn_group)
               && END-Y == 2048 && END-W == 35584, "inconsistent scratch layout");

enum { BAD_LAYOUT = 1, BAD_MODE, BAD_TRIT, STALE, BAD_STATUS, STILL_BUSY, TIMEOUT };
static volatile uint32_t invalid[2];
static volatile uint32_t job_error;

static inline void wn_fence(void) {
    asm volatile("fence rw,rw" ::: "memory");
}

static inline void rendezvous(void) {
    wn_fence();
    snrt_cluster_hw_barrier();
}

static int reserve(unsigned hart) {
    extern uint32_t _edram;
    uintptr_t sp, tp;
    asm volatile("mv %0, sp" : "=r"(sp));
    asm volatile("mv %0, tp" : "=r"(tp));
    invalid[hart] = snrt_cluster_base_addrl() != W || snrt_cluster_base_addrh() ||
                    snrt_is_dm_core() != (hart == 1) || (uintptr_t)cls() >= snrt_l1_end_addr() ||
                    tp >= (uintptr_t)cls() || sp > tp || sp < END + (1u << SNRT_LOG2_STACK_SIZE) ||
                    (uintptr_t)&_edram > DESCRIPTOR || (uintptr_t)snrt_l1_next() != W;
    rendezvous();
    if (hart == 1 && !invalid[0] && !invalid[1])
        invalid[1] = (uintptr_t)snrt_l1alloc(END-W) != W;
    rendezvous();
    if ((uintptr_t)snrt_l1_next() != END)
        invalid[hart] = 1;
    rendezvous();
    return invalid[0] || invalid[1];
}

static uint32_t compute(uint32_t mode) {
    if (wn_pack((const uint32_t *)W, (const uint32_t *)X, (wn_group *)PACKED))
        return BAD_TRIT;
    wn_fence();
    write_csr_obs(0x52);
    if (csrr_ss(WN_STATUS) || csrr_ss(STREAMER_BUSY_CSR))
        return STALE;
    csrw_ss(BASE_PTR_READER_0_LOW, PACKED);
    csrw_ss(BASE_PTR_READER_0_HIGH, 0);
    csrw_ss(S_STRIDE_READER_0_0, 8);
    csrw_ss(T_BOUND_READER_0_0, 2112);
    csrw_ss(T_STRIDE_READER_0_0, 8);
    csrw_ss(BASE_PTR_WRITER_0_LOW, Y);
    csrw_ss(BASE_PTR_WRITER_0_HIGH, 0);
    csrw_ss(S_STRIDE_WRITER_0_0, 8);
    csrw_ss(T_BOUND_WRITER_0_0, 256);
    csrw_ss(T_STRIDE_WRITER_0_0, 8);
    csrw_ss(WN_MODE, mode);
    csrw_ss(STREAMER_START_CSR, 1);

    for (unsigned i = 0; i < 100000; i++) {
        uint32_t status = csrr_ss(WN_STATUS);
        if (!wn_valid_status(mode, status))
            return BAD_STATUS;
        if (status & 2u) {
            if (csrr_ss(STREAMER_BUSY_CSR))
                return STILL_BUSY;
            wn_fence();
            write_csr_obs(0x53);
            return 0;
        }
    }
    return TIMEOUT;
}

static int finish(unsigned hart, uint32_t error) {
    if (hart != 0)
        return 0;
    *(volatile uint32_t *)COMPLETION = error ? (0xe0000000u | error) : 0x51a70001u;
    wn_fence();
    return (int)error;
}

int main(void) {
    unsigned hart = snrt_cluster_core_idx();
    if (snrt_cluster_core_num() != 2 || hart > 1 || reserve(hart))
        return finish(hart, BAD_LAYOUT);

    uint32_t mode = 0;
    rendezvous();
    if (hart == 0)
        write_csr_obs(0x51);
    rendezvous();
    if (hart == 0) {
        mode = *(volatile const uint32_t *)DESCRIPTOR;
        job_error = mode > 1 ? BAD_MODE : 0;
    }
    rendezvous();
    if (hart == 1 && !job_error) {
        snrt_dma_start_1d((void *)W, (const void *)HOST_W, X-W);
        snrt_dma_start_1d((void *)X, (const void *)HOST_X, PACKED-X);
        snrt_dma_wait_all();
    }
    rendezvous();
    if (hart == 0 && !job_error)
        job_error = compute(mode);
    rendezvous();
    uint32_t error = job_error;
    if (hart == 1 && !error) {
        snrt_dma_start_1d((void *)HOST_Y, (const void *)Y, END-Y);
        snrt_dma_wait_all();
    }
    rendezvous();
    return finish(hart, error);
}
