# EXP-077 direct build checks

Use two retained builds with their original adjacent receipts. In research/snax-demand set WN_DEMAND_D and WN_DEMAND_C to their respective snax_cluster directories. Use the sibling direct/install.py from the same revision.

    python3 -IB structure/direct_check.py "$WN_DEMAND_D" D
    python3 -IB structure/direct_check.py "$WN_DEMAND_C" C --controls
    python3 -IB -m unittest discover -s structure -v

These checks are read only. The mutations run on in-memory copies. The S arm uses the existing snax-pack checker.

The generated streamer file remains in the direct build because it supplies the CSR manager. The checker examines the installed connections, the retained Verilator state and the generated evaluation code. The C adapter retains the slot register for its replacement decision. In D the pinned compiler eliminates that state. The SRAM class number changes from 51 to 50 in both direct builds.

For each arm the C++ pin covers the relative names and file digests of all generated translation units and headers listed in the dependency record. Only the recorded checkout prefix in those files is replaced with a fixed marker. Source and output sizes are checked against the local records before comparing fingerprints. These are structural checks on one generator version. Separate evidence binds the linked executable, diagnostics and behavior.
