"""Read structural evidence from a built EXP-070 lab without running the model.

These checks are intentionally specific to the pinned generator. Check selected
equations and port bindings in generated SV plus whole-file digests (including
the surrounding branches and the build targets). This does not parse arbitrary
SV, run elaboration, or establish which executable consumed these sources.
Runtime traces must still check queue behaviour, every grant and memory commit.
"""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

TC = "target/snitch_cluster/"
GEN = TC + "generated/"
ACC = GEN + "snax_alu/snax_alu_"
HW = "hw/snitch_cluster/src/"
CC = ".bender/git/checkouts/common_cells-02aa01ee4a3b2e52/src/"
CFG = TC + "cfg/snax_alu_cluster.hjson"
STAMP = GEN + "cfg.stamp"
HEADER = TC + "sw/snax/snax-alu/include/streamer_csr_addr_map.h"
CLUSTER = GEN + "snax_alu_cluster_wrapper.sv"
MODEL = ACC + "Streamer.sv"
TOP = ACC + "wrapper.sv"
BRIDGE = ACC + "streamer_wrapper.sv"
HARNESS = TC + "test/testharness.sv"
TILE = "e2d9751d30cb6e91110fb50ce22506beaf077ee781e232cee480ddc77e3a6e76"
VLT = TC + "work-vlt/"
FILES = VLT + "files"
DEPS = VLT + "Vtestharness__verFiles.dat"
ROOT = VLT + "Vtestharness___024root.h"
SRAM = VLT + "Vtestharness_tc_sram_impl__pi51.h"
POST = (FILES, DEPS, ROOT, SRAM)
FILELIST_SHA = "8601b6740f566dd1d1a0858dd9ceb52bf29cee190699c0a7cd9622ac18a65980"
PINS = {
    CFG: "13853716097034003c08af7a657cabf8e869fc22cbbb3e3ad4724aa9f3f85de4",
    STAMP: "9af77204511f79f0011374b6f00a80b072f2d2f8732d9752c4c2f3a76d650688",
    HEADER: "68608f55d8145e52768521ec614d06de5ad376d82d94f59d5aef0078bf2c384f",
    CLUSTER: "8c5ad80f42f9d0a6f4991b4ac2bee344f37debbb1f6832e36d422470c94c45aa",
    MODEL: "c3595889c72474fb850ad1ede010ee5039fa0209e9884a551ff59ae9eb466b81",
    TOP: "04b81505283fcca458981d477be22d92ae945ad78e354a9afd1229efcb034849",
    BRIDGE: "9f5ef47eccc7cc6851ef644b73530bc6f099358db64e2572b4b0c06ee0babeca",
    HARNESS: "224df863e372f73f95f7eb2ea22a32a59e82ef5073b0251856eb53bfd501042b",
    GEN + "bender_targets.tmp": "b938ce11d7153b351c8209eb8558272bba056fabed75518eba6d2219f897ccc9",
    "Bender.yml": "33e6e7b5c8e6245b2b45a8a82e317bd91021f9826c953c903cbb5f2d827e36f8",
    "Bender.lock": "7fd988453ef93b83ef933260b54ab0500ccebc852bb00ca51a19afb99e955c06",
    "hw/snitch/src/csr_snax_def.sv": "9d03c4d9b3cc1dc12bc54b4b8497cd391453e2fac990dbf90c66d34dafa98dbe",
    "hw/snax_util/src/snax_intf_translator.sv": "0c7d4e0ec599b5d1e0ef98bc086c57d4affba1023f34c60d9041f1aed9bbd98c",
    "hw/mem_interface/src/mem_wide_narrow_mux.sv": "d2e663aa83bd9843b04b469d144fdf54c10fe153f1791d08c8d7e224ae36ec49",
    HW + "snitch_cluster.sv": "b857f7c73a870c943713c1913de8318f49dd896dc37d243aa5a951598f9cd3fd",
    HW + "snitch_tcdm_interconnect.sv": "f9ea16c84cfc6077c22eabc76ae7e5eb1ca486a568b70e6890d20630a6cb6359",
    HW + "snitch_data_mem.sv": "81487691230dbe01e0e008a79e51cae9bf2773459b644dc3b322d682b8b6f9ae",
    HW + "snitch_amo_shim.sv": "5f1ed54da6b94565dfe4df6ee6f776b1e1b5f4ee3ed1044231eb8b196336afaa",
    CC + "stream_xbar.sv": "092a9881343f4ad3074906b28b6cc859b5f6e2873a5f770711c05fc01dbb85d3",
    CC + "rr_arb_tree.sv": "f72bc188ea8253230a722bfb6436ab31b6e41c26020fa4ba4eebd93025984f7e",
}


def require(condition, msg):
    if not condition:
        raise ValueError(msg)


def read(root, name):
    path = root / name
    require(path.resolve() == path and path.is_file(), f"missing or linked input {name}")
    return path.read_bytes()


def normalize(name, raw):
    if name == STAMP:
        # Make records the originating checkout's absolute path and CFG checksum.
        marker = b"/" + CFG.encode() + b" "
        require(raw.startswith(b"/") and raw.count(marker) == 1 and raw.count(b"\n") == 1,
                "unexpected config stamp")
        raw = raw[raw.index(marker)+1:]
    if name == HEADER:
        raw, count = re.subn(rb"(?m)^// Generated at [0-9T:.Z+-]+\n", b"", raw)
        require(count == 1, "unexpected CSR timestamp")
    return raw


def compact(text):
    return re.sub(r"\s+", "", re.sub(r"//[^\n]*|/\*.*?\*/", "", text, flags=re.S))


def need(text, *terms):
    for term in terms:
        require(term in text, f"missing connection or equation {term}")


def geometry(s):
    cluster = s[CLUSTER]
    values = dict(re.findall(r"localparamintunsigned(\w+)=(\d+);", cluster))
    cores, depth, banks, narrow, wide = (int(values.get(k, 0)) for k in
                                         ("NrCores", "TCDMDepth", "NrBanks",
                                          "NarrowDataWidth", "WideDataWidth"))
    require((cores, depth, banks, narrow, wide) == (2, 512, 32, 64, 512), "cluster geometry")
    size = banks * depth * (narrow // 8)
    width = (size - 1).bit_length()
    need(s[CFG], "size:128,banks:32,sparse_interconnect:false", "snax_tcdm_ports:2")
    need(s[HARNESS], "snax_alu_cluster_wrapperi_snax_alu_cluster(",
         ".cluster_base_addr_i(ClusterBaseAddr)", ".hart_base_id_i(HartBaseID)")
    need(cluster, "ClusterBaseAddr=48'h10000000;", "HartBaseID=10'h0;", ".NrCores(2)",
         ".NarrowDataWidth(64)", ".WideDataWidth(512)", ".NrBanks(snax_alu_cluster_pkg::NrBanks)",
         ".TCDMDepth(snax_alu_cluster_pkg::TCDMDepth)", "NumSsrs[2]='{1,1};",
         ".Xdma(2'b10)", ".Xssr(2'b00)", ".SnaxUseCustomPorts(2'b00)",
         "SnaxNarrowTcdmPorts[2]='{2,0};", ".TotalSnaxNarrowTcdmPorts(2)",
         ".Topology(snitch_pkg::LogarithmicInterconnect)", ".RegisterTCDMCuts(0)",
         ".RegisterCoreReq(1)", ".RegisterCoreRsp(1)", ".SnaxTcdmPorts(2)",
         "i_snax_core_0_acc_0_snax_alu(", ".snax_req_addr_i(snax_csr_req[0].addr[31:0])",
         ".snax_tcdm_req_o(snax_tcdm_req[1:0])", ".snax_tcdm_rsp_i(snax_tcdm_rsp[1:0])")
    need(s[TOP], f"TCDMAddrWidth={width},", "SnaxTcdmPorts=2,", "DataWidth=64,")
    need(s[HW + "snitch_cluster.sv"], "return(NumSsrs[core]>1?NumSsrs[core]:1);",
         "NumTCDMIn=NrTCDMPortsCores+1;", ".NumInp(NumTCDMIn+TotalSnaxNarrowTcdmPorts)",
         ".NumOut(NrBanks)", ".MemoryResponseLatency(1+RegisterTCDMCuts)",
         ".req_i({axi_soc_req,tcdm_req,snax_tcdm_req_i})", ".sel_wide_i(sb_dma_req[i].q_valid)",
         ".Depth(RegisterTCDMCuts)", ".CsrAddrOffset(csr_snax_def::CSR_SNAX_BEGIN)")
    need(s[HW + "snitch_data_mem.sv"], ".NumWords(TCDMDepth)", ".NumPorts(1)", ".Latency(1)")
    interconnect = s[HW + "snitch_tcdm_interconnect.sv"]
    active = interconnect.partition("begin:gen_xbar")[2].partition(")i_stream_xbar(")[0]
    need(active, "stream_xbar#(", ".ExtPrio(1'b0)", ".LockIn(1'b1)",
         ".OutSpillReg(1'b0)", ".AxiVldRdy(1'b1)")
    need(interconnect,
         "bank_select[i]=req_i[i].q.addr[ByteOffset+:SelWidth];",
         "addr:req_i[i].q.addr[ByteOffset+SelWidth+:MemAddrWidth]",
         "valid:req_i[i].q_valid&rsp_o[i].q_ready", ".Depth(MemoryResponseLatency)")
    need(s[CC + "stream_xbar.sv"], "rr_arb_tree#(", ".ExtPrio(ExtPrio)", ".LockIn(LockIn)")
    need(s["hw/mem_interface/src/mem_wide_narrow_mux.sv"], "if(sel_wide_i)",
         "in_narrow_rsp_o[i].q_ready=1'b0;")
    lanes = wide // narrow
    return dict(cores=cores, compute=0, dma=1, banks=banks, words_per_bank=depth, word_bits=narrow,
                tcdm_bytes=size, address_bits=width, superbanks=banks//lanes, wide_lanes=lanes,
                xbar=[cores+1+2, banks], arbitration="internal RR, lock-in, wide precedence",
                tcdm_cuts=0, response_edges=1)


def queues(model):
    # Check each queue in its actual module, including active RAM and pointers.
    for width in (17, 64):
        need(model, f"reg[{width-1}:0]Memory[0:7];")
        for mover in ("Reader", "Writer"):
            role = "DataBuffer" if width == 64 else "AddressBufferFIFO"
            name = f"snax_alu__C0_{mover}_{role}_Queue_W{width}_D8"
            need(model, f"{name}queues_0(", f"module{name}(")
            q = model.split(f"module{name}(", 1)[1].split("endmodule", 1)[0]
            need(q, "reg[2:0]enq_ptr_value;", "reg[2:0]deq_ptr_value;",
                 "empty=ptr_match&~maybe_full;", f"ram_8x{width}ram_ext(",
                 ".W0_en(do_enq)", ".R0_addr(deq_ptr_value)", ".W0_addr(enq_ptr_value)",
                 "if(~(do_enq==do_deq))maybe_full<=do_enq;")
            if width == 17:
                need(q, "io_enq_ready_0=io_deq_ready|~(ptr_match&maybe_full);",
                     "io_deq_valid=~empty;")
            elif mover == "Reader":
                need(q, "io_deq_valid_0=io_enq_valid|~empty;",
                     "io_deq_bits=empty?io_enq_bits:_ram_ext_R0_data;",
                     "io_enq_ready=io_deq_ready|~(ptr_match&maybe_full);",
                     "do_deq=~empty&io_deq_ready&io_deq_valid_0;",
                     "do_enq=~(empty&io_deq_ready)&io_enq_ready&io_enq_valid;")
            else:
                need(q, "io_deq_valid=~empty;", "io_enq_ready=~full;",
                     "do_deq=io_deq_ready&~empty;", "do_enq=~full&io_enq_valid;")
    # Flow-through storage is distinct from credit, which counts returned AND
    # in-flight words until the actual tile pop, including bypass replacement.
    need(model, ".io_in_0_valid(io_tcdmRsp_0_valid)", ".io_in_0_bits(io_tcdmRsp_0_bits_data)",
         "io_out_tcdmReq_valid_0=io_in_addr_valid&io_reqrspLink_rspReady;",
         "io_out_tcdmReq_valid_0=io_in_addr_valid&io_in_data_valid;",
         "io_lastVal=value==4'h8;", ".io_tickUp(io_reqrspLink_reqSubmit)",
         ".io_tickDown(io_out_dataFifoPopped)", "if(io_tickUp^io_tickDown)",
         ".io_0_out_dataFifoPopped(_outputDataRepeat_io_in_ready&_dataBuffer_io_out_0_valid)",
         "io_reqrspLink_rspReady=~_fifoUtilizationCounter_io_lastVal|io_out_dataFifoPopped;")
    return dict(depth=8, reader_flow=True, reader_pipe=True, writer_flow=False,
                writer_pipe=False, address_flow=False, address_pipe=True)


def csr(s, header):
    need(s["hw/snitch/src/csr_snax_def.sv"], "CSR_SNAX_BEGIN=12'h3c0;")
    need(s["hw/snax_util/src/snax_intf_translator.sv"],
         "snax_csr_req_in.addr=snax_req_i.data_argb-CsrAddrOffset;")
    registers = dict(re.findall(r"(?m)^#define (\w+) (\d+)$", header))
    names = []
    for mover in ("READER_0", "WRITER_0"):
        names.extend([f"BASE_PTR_{mover}_LOW", f"BASE_PTR_{mover}_HIGH",
                      f"S_STRIDE_{mover}_0", f"T_BOUND_{mover}_0", f"T_STRIDE_{mover}_0"])
    names += ["STREAMER_START_CSR", "STREAMER_BUSY_CSR", "STREAMER_PERFORMANCE_COUNTER_CSR"]
    for address, name in enumerate(names, 960):
        require(registers.get(name) == str(address), "CSR mismatch " + name)
    need(s[MODEL], "io_reqRspIO_req_bits_addr==32'hA;",
         "io_readWriteRegIO_valid=writeReg&_io_readWriteRegIO_valid_T&"
         "io_reqRspIO_req_bits_strb[0]&io_reqRspIO_req_bits_data[0];",
         "streamer_config_fire=~cstate&_csrManager_io_readWriteRegIO_valid;",
         "{io_readOnlyReg_1},{io_readOnlyReg_0},{regs_10}",
         ".io_readOnlyReg_0({31'h0,cstate})", ".io_readOnlyReg_1(performance_counter)",
         "assignwn_fire_o=streamer_config_fire;", "assignwn_busy_o=cstate;")
    need(s[TOP], "local_select=snax_req_addr_i>=13;", "mode_we=write_csr&&snax_req_addr_i==13;",
         "write_csr=accepted&&snax_req_write_i;", "status_data<=status;",
         "snax_req_addr_i>14", ".mode(snax_req_data_i[0])", ".start(fire)", ".mover_busy(busy)")
    # 17-bit local AGUs consume low pointer, bound and temporal stride only.
    # High pointers and single-lane spatial strides still have software CSRs.
    for n, role in enumerate(("Reader", "Writer")):
        begin = f"snax_alu__C0_{role}{role.lower()}_0("
        need(s[MODEL], begin)
        instance = s[MODEL].split(begin, 1)[1].split(");", 1)[0]
        need(instance, ".io_start(streamer_config_fire)",
             f".io_tcdmReq_0_valid(io_data_tcdm_req_{n}_valid)",
             f".io_tcdmReq_0_ready(io_data_tcdm_req_{n}_ready)",
             f".io_tcdmReq_0_bits_addr(io_data_tcdm_req_{n}_bits_addr)")
        for label, slot in (("ptr", 0), ("temporalBounds_0", 3), ("temporalStrides_0", 4)):
            reg = n*5 + slot
            need(instance, f".io_aguCfg_{label}(streamer_config_fire?"
                 f"_csrManager_io_readWriteRegIO_bits_{reg}[16:0]:csrCfgReg_{reg}[16:0])")
    return dict(reader=960, writer=965, start=970, busy=971, counter=972, mode=973, status=974)


def attachment(s, raw):
    targets = raw[GEN + "bender_targets.tmp"].split()
    require(targets == b"-t snitch_cluster -t snax_alu_cluster -t snax_alu".split(),
            "Bender targets")
    need(s["Bender.yml"], MODEL, TOP, BRIDGE, CLUSTER)
    # Bender also lists stock ALU source. It must have no live instantiation.
    names = re.findall(rb"(?m)^module (\w+)", raw[TOP])
    require(names == [b"snax_alu_wrapper", b"wn_attachment", b"ternary_tile"]
            and b"snax_alu_shell" not in raw[TOP], "unexpected accelerator hierarchy")
    _, marker, tile = raw[TOP].rpartition(b"/* Generated by Yosys")
    require(marker and sha256(marker+tile).hexdigest() == TILE, "wrong embedded tile")
    for name in ("wn_attachment.sv", "trace.svh"):
        source = Path(__file__).with_name(name).read_bytes()
        require(raw[TOP].count(source) == 1, "embedded source drift " + name)
    need(s[TOP], "wn_attachmenti_wn(", "ternary_tilei_tile(", ".clk(clk_i)", ".rst(!live)",
         ".wn_busy_o(busy)", ".wn_fire_o(fire)", ".in_data(to_tile)", ".out_data(from_tile)",
         ".acc2stream_0_data_i(from_tile)", ".stream2acc_0_data_o(to_tile)",
         "snax_tcdm_req_o=mover_req;", "mover_rsp=snax_tcdm_rsp_i;",
         "snax_tcdm_req_o[0].q_valid=gate_valid;", "mover_rsp[0].q_ready=gate_ready;",
         ".rd_valid(mover_req[0].q_valid)", ".wr_valid(mover_req[1].q_valid)",
         ".rd_rsp(tcdm_rsp_i[0].p_valid)", ".wr_rsp(tcdm_rsp_i[1].p_valid)")
    need(s[BRIDGE], "snax_alu_Streameri_snax_alu_streamer_top(", ".clock(clk_i)", ".reset(~rst_ni)",
         "tcdm_req_o[i].q.amo=reqrsp_pkg::AMONone;",
         "tcdm_req_o[i].q.user.tcdm_priority=tcdm_req_priority[i];")
    need(s[MODEL], "assignio_data_in_ready=io_data_out_ready;",
         "assignio_data_out_valid=io_data_in_valid;", "assignio_data_out_bits=io_data_in_bits;",
         "assignio_data_tcdm_req_0_bits_data=64'h0;")
    for n, role in enumerate(("reader", "writer")):
        need(s[CFG], f"data_{role}_params:{{spatial_bounds:[[1]],"
             "temporal_dim:[1],num_channel:[1],fifo_depth:[8],dynamicPriority:[false],"
             "higherStaticPriority:[false],}")
        need(s[MODEL], f"assignio_data_tcdm_req_{n}_bits_priority=1'h0;",
             f"assignio_data_tcdm_req_{n}_bits_write=1'h{n};",
             f"assignio_data_tcdm_req_{n}_bits_strb=8'hFF;")
        need(s[BRIDGE], f".io_data_tcdm_req_{n}_valid(tcdm_req_q_valid[{n}])",
             f".io_data_tcdm_req_{n}_ready(tcdm_rsp_q_ready[{n}])",
             f".io_data_tcdm_rsp_{n}_valid(tcdm_rsp_p_valid[{n}])",
             f".io_data_tcdm_rsp_{n}_bits_data(tcdm_rsp_data[{n}])")
    return dict(reader=0, writer=1, priority=[0, 0], tile_sha256=TILE)


def postbuild(raw, extra):
    # The Verilator response file and dependency records retain absolute
    # build paths. Require one consistent original root, but never follow it.
    prefix = extra[STAMP].partition(CFG.encode())[0]
    require(re.fullmatch(rb"/[A-Za-z0-9_./+-]+/", prefix), "invalid checkout prefix")
    files = extra[FILES]
    listed, normalized = [], bytearray()
    for line in files.splitlines():
        path = line.removeprefix(b"+incdir+")
        if path and not path.startswith(b"+define+"):
            require(path.startswith(prefix), "mixed compile roots")
            listed.append(path[len(prefix):])
            line = line.replace(prefix, b"", 1)
        normalized.extend(line + b"\n")
    require(sha256(normalized).hexdigest() == FILELIST_SHA, "unexpected Verilator file list")
    deps = extra[DEPS]
    commands = re.findall(rb'(?m)^C "(.*)"$', deps)
    expected = (b"--Mdir work-vlt/ -f work-vlt/files --timing -Wno-BLKANDNBLK -Wno-LITENDIAN "
                b"-Wno-CASEINCOMPLETE -Wno-CMPCONST -Wno-WIDTH -Wno-WIDTHCONCAT -Wno-UNSIGNED "
                b"-Wno-UNOPTFLAT -Wno-fatal +define+SYNTHESIS --unroll-count 1024 "
                b"--cc --build --top-module testharness")
    require(len(commands) == 1 and re.sub(rb" -j [1-9][0-9]* ", b" ", commands[0], count=1)
            == expected, "Verilator command")
    sources = re.findall(rb'(?m)^S +(\d+) (?: *\d+ ){4} *\d+ "([^"]+)"$', deps)
    for name, content in raw.items():
        if name.endswith(".sv"):
            key = name.encode()
            sizes = [int(size) for size, path in sources if path == prefix+key]
            require(listed.count(key) == 1 and sizes == [len(content)], "source binding " + name)

    # Inspect flattened Verilator design state as well as generated RTL.
    hier = extra[ROOT].decode().replace("__DOT__", ".").replace("__BRA__", "[").replace("__KET__", "]")
    require("snax_alu_shell" not in hier and "gen_sparse_interconnect" not in hier,
            "inactive design in Verilator hierarchy")
    require(set(re.findall(r"\.gen_core\[(\d+)\]", hier)) == {"0", "1"}, "core instances")
    cluster = "testharness.i_snax_alu_cluster."
    core = cluster + "i_cluster."
    accelerator = cluster + "i_snax_core_0_acc_0_snax_alu."
    stream = accelerator + "i_stream.i_snax_alu_streamer_top."
    need(hier, accelerator+"i_wn.i_tile.state;", accelerator+"i_wn.streaming;",
         stream+"reader_0.responsers.DataResponser_0.fifoUtilizationCounter.value;")
    for role in ("reader_0", "writer_0"):
        inst = stream + role + "."
        need(hier, "VlUnpacked<IData/*16:0*/, 8> "+inst+"addressgen.outputBuffer.queues_0.ram_ext.Memory;",
             "VlUnpacked<QData/*63:0*/, 8> "+inst+"dataBuffer.queues_0.ram_ext.Memory;")
    need(extra[SRAM].decode(), "VlUnpacked<QData/*63:0*/, 512> __PVT__i_tc_sram__DOT__sram;")
    xbar = core + ("gen_yes_snax_tcdm_interconnect.gen_logarithmic_interconnect."
                   "i_tcdm_interconnect.gen_xbar.i_stream_xbar.gen_outs")
    require(hier.count(xbar+"[") == 32 and hier.count(core+"i_snitch_data_mem.gen_banks[") == 32,
            "unexpected bank or arbiter count")
    for bank in range(32):
        need(hier, "Vtestharness_tc_sram_impl__pi51* __PVT__"+core+
             f"i_snitch_data_mem.gen_banks[{bank}].i_data_mem;",
             core+f"gen_tcdm_super_bank[{bank//8}].gen_tcdm_bank[{bank%8}].i_amo_shim;",
             "Vtestharness_rr_arb_tree__N5_Tz124_E0_A1_L1* __PVT__"+xbar+f"[{bank}].i_rr_arb_tree;")
    return dict(top="testharness", arbiters=32, banks=32, queues=4, files_sha256=FILELIST_SHA)


def check(root):
    """Validate an integrated snax_cluster directory without invoking tools."""
    root = Path(root).resolve(strict=True)
    inputs = {key: read(root, key) for key in (*PINS, *POST)}
    raw = {key: normalize(key, inputs[key]) for key in PINS}
    s = {name: compact(content.decode()) for name, content in raw.items()}
    report = dict(geometry=geometry(s), queues=queues(s[MODEL]),
                  csr=csr(s, raw[HEADER].decode()), attachment=attachment(s, raw))
    for name, expected in PINS.items():
        require(sha256(raw[name]).hexdigest() == expected, "unexpected source digest " + name)
    report["verilator"] = postbuild(raw, inputs)
    report["pins_sha256"] = sha256(json.dumps(PINS, sort_keys=True).encode()).hexdigest()
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cluster", type=Path)
    print(json.dumps(check(parser.parse_args().cluster), sort_keys=True))
