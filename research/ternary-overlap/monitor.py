"""Independent pre-edge monitor for EXP-069 pairs. No HDL dependencies.

Call step once per rising edge with settled values. Groups, blocks and table
entries are zero based. A frame spans the first offered header through the
last accepted result, inclusive. Output arithmetic belongs to the dot oracle.
"""
from collections import deque


class Monitor:
    def __init__(self):
        self.edges = self.aborts = self.resets = self.max_count = 0
        self.frames = []
        self.held_in = None
        self._clear_frame()

    def _clear_frame(self):
        self.frame = self.building = self.held_out = None
        self.banks = [None, None]  # Last fully written group in each half.
        self.queue = deque()

    def _require(self, condition, message):
        if not condition:
            raise ValueError(f"edge {self.edges}: {message}")

    def step(self, *, rst, i_valid, i_ready, i_data, o_valid, o_ready, o_data,
             load, push, issue, issue_word, issue_group, issue_block,
             build, build_group, entry, count, rptr, wptr, read_bank, write_bank):
        self.edges += 1
        require = self._require
        require(rst in (0, 1), "invalid reset bit")
        if rst:
            require(not i_ready and not o_valid, "transfer enabled on reset")
            self.aborts += int(self.frame is not None)
            self.resets += 1
            self.held_in = None
            self._clear_frame()
            return

        require(all(bit in (0, 1) for bit in (i_valid, i_ready, o_valid, o_ready,
                                             load, push, issue, build)), "invalid control bit")
        if self.held_in is not None:
            require(i_valid and i_data == self.held_in[0], "input withdrawn or changed")
        if i_valid:
            require(0 <= i_data < 2**64, "invalid input width")
            if self.held_in is None:
                self.held_in = (i_data, self.edges)
        if self.frame is None:
            require(count == rptr == wptr == 0, "FIFO not empty or pointers not reset")
            if not i_valid:
                require(not (load or push or issue or build or o_valid), "event outside frame")
                return
            # A source may already be holding a header across the previous drain.
            delay = self.edges - self.held_in[1]
            self.frame = dict(cycles=delay, inputs=0, loads=0, pushes=0, issues=0,
                              builds=0, outputs=0, overlaps=0, max_count=0, last_issue=0,
                              input_gaps=0, input_wait=delay, output_wait=0, output_gaps=0,
                              schedule_misses=delay)
        f = self.frame
        f["cycles"] += 1
        require(count == len(self.queue) <= 8, "FIFO occupancy mismatch")
        require(rptr == f["issues"] % 16 and wptr == f["pushes"] % 16, "FIFO pointer mismatch")
        require(not (push and issue and rptr == wptr), "FIFO address collision")

        group, slot = divmod(f["inputs"], 33)
        taken = i_valid and i_ready
        require(not taken or group < 64, "input accepted during drain")
        require(load == (taken and slot == 0) and push == (taken and slot != 0),
                "load or push differs from accepted input")
        if group < 64:
            if not i_valid:
                f["input_gaps"] += 1
            elif not i_ready:
                f["input_wait"] += 1
                f["schedule_misses"] += 1

        # Read the pre-edge FIFO and table state before admitting any new data.
        require(build == (self.building is not None), "missing or extra build edge")
        if build:
            require((build_group, entry) == self.building, "wrong build group or entry")
            require(write_bank == build_group % 2, "wrong write bank")
            require(not self.queue or self.queue[0][0] >= build_group - 1,
                    "table overwrite with an older group queued")
        eligible = bool(self.queue) and self.banks[self.queue[0][0] % 2] == self.queue[0][0]
        if issue:
            require(eligible, "empty queue or incomplete table at issue")
            g, block, word = self.queue.popleft()
            require((issue_group, issue_block) == (g, block), "out-of-order group or block")
            require(issue_word == word, "issued word differs from oldest accepted weight")
            require(read_bank == g % 2, "wrong read bank")
            if build:
                require(read_bank != write_bank, "simultaneous table bank conflict")
                f["overlaps"] += 1
            f["issues"] += 1
            f["last_issue"] = f["cycles"]
        elif eligible:
            f["schedule_misses"] += 1

        if build:
            f["builds"] += 1
            if entry == 7:
                self.banks[write_bank] = build_group
                self.building = None
            else:
                self.building = (build_group, entry + 1)
        if taken:
            self.held_in = None
            f["inputs"] += 1
            if load:
                require(i_data >> 32 == 0, "nonzero header padding")
                require(not build, "new header before previous build finished")
                self.banks[group % 2] = None
                self.building = (group, 0)
                f["loads"] += 1
            else:
                self.queue.append((group, slot - 1, i_data))
                require(len(self.queue) <= 8, "FIFO overflow")
                f["pushes"] += 1
                f["max_count"] = max(f["max_count"], len(self.queue))
                self.max_count = max(self.max_count, len(self.queue))

        # Final issue, two arithmetic drain edges, then the first output.
        due = f["issues"] == 2048 and f["cycles"] >= f["last_issue"] + 3
        if self.held_out is not None:
            require(o_valid and (o_data & 0x3ffff) == self.held_out, "output withdrawn or changed")
        if not o_valid:
            if due:
                f["output_gaps"] += 1
                f["schedule_misses"] += 1
            return
        require(due, "premature or extra output")
        require(-(1 << 17) <= o_data < (1 << 18), "invalid output width")
        if not o_ready:
            self.held_out = o_data & 0x3ffff
            f["output_wait"] += 1
            return
        self.held_out = None
        f["outputs"] += 1
        if f["outputs"] == 256:
            require(not self.queue and self.building is None and f["inputs"] == 2112
                    and f["loads"] == 64 and f["builds"] == 512 and f["pushes"] == 2048,
                    "incomplete frame at final output")
            self.frames.append(f)
            self._clear_frame()

    def finish(self):
        """Return completed-frame counts. Aborted work only affects global counters."""
        self._require(self.frame is None and self.held_in is None, "partial input or output frame")
        self._require(self.frames, "no completed frames")
        return dict(edges=self.edges, resets=self.resets, aborts=self.aborts, max_count=self.max_count,
                    completed=len(self.frames), frames=[f.copy() for f in self.frames])


def check_faults(samples):
    """Independently corrupt two observed events. Leave the original trace intact."""
    valid = Monitor()
    overlap = stale = None
    pending_bank = pending_word = previous = None
    for index, sample in enumerate(samples):
        valid.step(**sample)
        if sample["rst"]:
            pending_bank = pending_word = previous = None
        elif sample["issue"]:
            if sample["build"] and pending_bank is None:
                pending_bank = index
            if previous is not None and previous != sample["issue_word"] and pending_word is None:
                pending_word = (index, previous)
            previous = sample["issue_word"]
        elif sample["o_valid"] and sample["o_ready"] and valid.frame is None:
            # Keep injections inside complete frames, ignoring any aborted prefix.
            if overlap is None:
                overlap = pending_bank
            if stale is None:
                stale = pending_word
            pending_bank = pending_word = previous = None
    valid.finish()
    if overlap is None or stale is None:
        raise ValueError("fault control requires overlap and two distinct issued words")

    def inject(index, change, reason, name):
        replay = Monitor()
        for i in range(index):
            replay.step(**samples[i])
        try:
            replay.step(**(samples[index] | change))
        except ValueError as exc:
            if reason not in str(exc):
                raise
            return dict(name=name, expected_failure_detected=True, detail=str(exc))
        raise ValueError(f"undetected fault: {name}")

    return [
        inject(overlap, {"read_bank": samples[overlap]["read_bank"] ^ 1},
               "wrong read bank", "flipped overlap read bank"),
        inject(stale[0], {"issue_word": stale[1]},
               "oldest accepted weight", "repeated stale issue word"),
    ]
