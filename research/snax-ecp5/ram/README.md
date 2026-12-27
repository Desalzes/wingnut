# EXP-075 mapped RAM simulation

From research/snax-ecp5 with WN_OSS_CAD_SUITE pointing to OSS CAD Suite 20261216 and an existing empty output directory:

    python3 -IB -m unittest discover -s ram -p test_model.py -v
    python3 -IB ram/model.py "$WN_OSS_CAD_SUITE" mapped.json out/cells.v > out/ram.json

Compile the new self-contained cells.v **only for simulation**, with Icarus -g2012, the matching mapped Verilog and the host testbench. Omit the stock cell file. The helper pins the installed Yosys simulation files and RAM maps, inlines the original includes and gives DP16KD a body. It refuses to overwrite an existing library. Keep the original mapped JSON and Verilog together. The caller must bind those two outputs to the same run. The report counts instances by width and records the shared clock net and SHA-256 digests.

## Accepted subset

The model follows share/yosys/lattice/brams_16kd.txt and brams_map_16kd.v. All instances must be in wn_shell, with one shared rising-edge clock, direct muxes, low select and reset pins, NOREG, NORMAL, zero initialization and no modeled global reset. Matching SYNC or ASYNC reset parameters are inert with resets tied low. The mapper's AUTO and mapped DISABLED global reset values are accepted. A disabled read holds its prior output. After an enabled edge, the selected word becomes available for the following cycle.

- The 36-bit mapping (lines 254–487) writes through A and reads through B at AD[13:5]. The low half uses DIA and DOA. ADA[3:0] enables four successive 9-bit lanes, least significant first.
- The 18-bit mapping (lines 1–249) allows a single write-capable side with AD[13:4] and two 9-bit lanes selected by AD[1:0]. Either side may be the reader.

The store and outputs start at zero. The shell fills the store before use. Unused low address pins and data padding do not provide address bits. An indeterminate enabled write mask or active write address stops simulation. An enabled physical read colliding with an active write returns X for the whole word and retains the write. This accommodates unused replica outputs without asserting a defined silicon collision value. The shell must separately reject logical collisions and prove its byte range, depth, enables, actual storage contents and response protocol.

The tests instantiate both installed mapper wrappers with only port-list syntax adapted to Icarus. They sweep every address, update individual lanes, test simultaneous service, holds and collision behavior, and require distinct detection of wrong address, lane, data and width controls. These are functional component tests. They do not validate a complete mapped design, routed timing or a physical device.
