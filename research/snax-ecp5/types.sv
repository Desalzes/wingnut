// SPDX-License-Identifier: Apache-2.0
// Standalone subset at the SNAX wrapper boundary. No atomic operations.
package reqrsp_pkg;
    typedef logic [3:0] amo_op_e;
    localparam amo_op_e AMONone = 4'd0;
endpackage

package wn_types;
    typedef struct packed {
        logic core_id, is_core, tcdm_priority;
    } user_t;
    typedef struct packed {
        logic [16:0] addr;
        logic write;
        reqrsp_pkg::amo_op_e amo;
        logic [63:0] data;
        logic [7:0] strb;
        user_t user;
    } payload_t;
    typedef struct packed {payload_t q; logic q_valid;} req_t;
    typedef struct packed {logic [63:0] data;} word_t;
    typedef struct packed {word_t p; logic p_valid, q_ready;} rsp_t;
endpackage
