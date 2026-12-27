"""Prospective CAP-005 reference for two credits, independent of any RTL.

A word is an opaque, nonempty string. None means no upstream offer. Signals
are sampled before an edge. Reset discards all words and suppresses transfers,
with no claim about combinational outputs during reset. The finite cases
describe this abstract interface only. They do not verify a submission.
"""

from dataclasses import asdict, dataclass
from itertools import product
import json


@dataclass(frozen=True)
class State:
    words: tuple[str, ...] = ()  # Oldest first, including the in-flight word.
    pipe_valid: bool = False     # Accepted on the preceding edge.

    def __post_init__(self):
        if (type(self.words) is not tuple or len(self.words) > 2
                or any(type(word) is not str or not word for word in self.words)
                or type(self.pipe_valid) is not bool or (self.pipe_valid and not self.words)):
            raise ValueError("invalid two-credit state")

    @property
    def credits(self):
        return 2 - len(self.words)

    @property
    def fifo_count(self):
        return len(self.words) - int(self.pipe_valid)

    def record(self):
        return dict(words=list(self.words), pipe_valid=self.pipe_valid,
                    credits=self.credits, fifo_count=self.fifo_count)


@dataclass(frozen=True)
class Edge:
    before: State
    offer: str | None
    dn_ready: bool
    reset: bool
    up_ready: bool | None
    dn_valid: bool | None
    dn_data: str | None
    accepted: bool
    popped: bool
    after: State

    def record(self):
        return dict(asdict(self), before=self.before.record(), after=self.after.record())


def step(state: State, offer: str | None, dn_ready: bool, *, reset=False) -> Edge:
    """Sample both handshakes from the old state. A full pop frees credit next cycle."""
    if (type(dn_ready) is not bool or type(reset) is not bool
            or (offer is not None and (type(offer) is not str or not offer))):
        raise ValueError("expected Boolean controls and a symbolic offer or None")
    if reset:
        return Edge(state, offer, dn_ready, True, None, None, None, False, False, State())

    ready = state.credits > 0
    valid = bool(state.words)
    head = state.words[0] if valid else None
    accepted = ready and offer is not None
    popped = valid and dn_ready
    remaining = state.words[1:] if popped else state.words
    after = State(remaining + ((offer,) if accepted else ()), accepted)
    if after.credits != state.credits + popped - accepted:
        raise ValueError("credit conservation failed")
    if valid and not dn_ready and after.words[:1] != (head,):
        raise ValueError("stalled head changed")
    return Edge(state, offer, dn_ready, False, ready, valid, head, accepted, popped, after)


def matrix() -> list[Edge]:
    """Visit every reachable control state, renaming the queued words A, B."""
    states = [State()]
    edges = []
    for state in states:
        for offer, ready in product((None, "C"), (False, True)):
            edge = step(state, offer, ready)
            edges.append(edge)
            target = State(tuple("AB"[:len(edge.after.words)]), edge.after.pipe_valid)
            if target not in states:
                states.append(target)
    if len(states) != 5 or len(edges) != 20:
        raise ValueError("unexpected reachable control space")
    return edges


def witness():
    """Shortest prefix exposing ready computed from stored words alone.

    Both edges have dn_ready low. The first starts empty, so only the
    second has a valid stalled head. No third transfer is executed.
    """
    prefixes = [()]
    for depth, word in enumerate("ABC"):
        following = []
        for path in prefixes:
            state = path[-1].after if path else State()
            missing_credit_ready = state.fifo_count < 2
            if missing_credit_ready != (state.credits > 0):
                if depth != 2 or state != State(("A", "B"), True):
                    raise ValueError("unexpected earliest credit discrepancy")
                return dict(prefix=[edge.record() for edge in path],
                            observation=state.record(), offer=word, dn_ready=False,
                            up_ready=state.credits > 0, missing_credit_ready=missing_credit_ready)
            for offer, ready in product((None, word), (False, True)):
                following.append(path + (step(state, offer, ready),))
        prefixes = following
    raise ValueError("missing credit discrepancy was not observed")


def report():
    return dict(scope="abstract two-credit FIFO only",
                reset=step(State(("A", "B"), True), "C", True, reset=True).record(),
                matrix=[edge.record() for edge in matrix()], witness=witness())


if __name__ == "__main__":
    print(json.dumps(report(), sort_keys=True, separators=(",", ":")))
