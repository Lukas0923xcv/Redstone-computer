"""Drives the clock in the simulator the way the computer does, and measures it.

`python -m console.modules.clock.bench` writes delays.json.

Times: an input switched at tick t can cause the first change at t + 1. Port times are the
ticks at which the output repeater has its new level.
"""
import json
from functools import lru_cache
from pathlib import Path

from console import arch
from rsc.sim import Bench

from .generate import SPACING, START_TO_P1, W, build

CONTROLS = ("HALT", "SHORT", "LONG")
KINDS = {"normal": (0, 0, 0), "short": (0, 1, 0), "long": (0, 0, 1), "hlt": (1, 1, 0)}
SETUP = arch.budget("clock", "HALT, SHORT, LONG", "phase gate")


@lru_cache
def circuit(spacing=()):
    return build(dict(spacing))


def cycle_of(kind, s=SPACING):
    return ((s["P1-P2 long"] if kind == "long" else s["P1-P2"]) + s["P2-P3"]
            + (s["P3-P1 short"] if kind == "short" else s["P3-P1"]))


class Rig(Bench):
    def __init__(self, built=None, spacing=SPACING, **kw):
        super().__init__(*(built or circuit(tuple(spacing.items()))), **kw)
        self.s = {**SPACING, **spacing}

    def play(self, total, events):
        """events: [(tick, input, level)]. Returns {output: [(rise, fall)]}, fall None if still
        1 at the end, rise -1 if already 1 at the start."""
        traces, now = {n: [] for n in self.outputs}, 0
        for t, name, level in [*sorted(events, key=lambda e: e[0]), (total, None, 0)]:
            if t > now or name is None:
                for n, part in zip(traces, self.sim.trace(t - now, self.outputs.values())):
                    traces[n] += part if not traces[n] else part[1:]
                now = t
            if name and self.state[name] != level:
                self.state[name] = level
                self.sim.use(self.levers[name])
        out = {}
        for n, tr in traces.items():
            assert set(tr) <= {0, 15}, f"{n} has levels {set(tr)}"
            edges = [-1] * (tr[0] > 0) + [i for i in range(1, len(tr)) if tr[i] != tr[i - 1]]
            edges += [None] * (len(edges) % 2)
            out[n] = list(zip(edges[::2], edges[1::2]))
        return out

    def set(self, kind):
        """Hold the controls of one instruction, clock at rest."""
        self.play(12, control_events(0, kind))

    def is_idle(self):
        return self.sim.settle()[0] == 0 and not any(self.sim.get(self.outputs.values()))


def press(t, name, width=10):
    return [(t, name, 1), (t + width, name, 0)]


def control_events(t, kind):
    return [(t, n, v) for n, v in zip(CONTROLS, KINDS[kind])]


def first_p1(kind, s=SPACING):
    return START_TO_P1 + (0 if kind == "short" else s["P3-P1"] - s["P3-P1 short"])


def program(kinds, s=SPACING, setup=SETUP, rng=None):
    """Events and expected P1 times for START at 0 and these instructions.

    The controls of each instruction arrive `setup` rt before the P1 that a short cycle would
    have. With rng they flicker from the previous P3 on until then.
    """
    events, p1 = [*press(0, "START"), *control_events(-1, kinds[0])], [first_p1(kinds[0], s)]
    events = [(max(t, 0), *e) for t, *e in events]
    for before, kind in zip(kinds, kinds[1:]):
        p3 = p1[-1] + (s["P1-P2 long"] if before == "long" else s["P1-P2"]) + s["P2-P3"]
        short = p3 + s["P3-P1 short"]
        if rng:
            for t in rng.sample(range(p3, short - setup), 12):
                events.append((t, rng.choice(CONTROLS), rng.randrange(2)))
        events += control_events(short - setup, kind)
        if kind == "hlt":
            return events, p1, short
        p1.append(short + (0 if kind == "short" else s["P3-P1"] - s["P3-P1 short"]))
    return events, p1, p1[-1] + cycle_of(kinds[-1], s)


def measure():
    out = {}
    works = []
    for setup in range(SETUP + 2, -3, -1):
        try:
            for kinds in (["normal", "short"] * 2, ["short", "normal"] * 2, ["normal", "long"] * 2,
                          ["long", "normal"] * 2, ["short", "long"] * 2, ["long", "short"] * 2,
                          ["normal", "hlt"], ["short", "hlt"], ["long", "hlt"]):
                with Rig() as r:
                    events, p1, end = program(kinds, setup=setup)
                    assert [a for a, _ in r.play(end + 40, events)["P1"]][:len(p1)] == p1
                    assert kinds[-1] != "hlt" or r.sim.settle()[0] == 0
        except AssertionError:
            break
        works.append(setup)
    out["HALT, SHORT, LONG -> phase gate"] = min(works)
    with Rig() as r:
        r.set("short")
        seen = r.play(300, press(0, "START"))
        out["START -> P1, short first instruction"] = seen["P1"][0][0]
        out["START -> RUN"] = seen["RUN"][0][0]
        out["P1, P2, P3 width"] = seen["P1"][0][1] - seen["P1"][0][0]
        r.set("long")
        r.play(400, press(0, "RESET"))
    with Rig() as r:
        seen = r.play(500, press(0, "RESET"))
        (up, down), = seen["RST"]
        out["RESET -> RST = 1"], out["RST width"] = up, down - up
        r.set("short")
        first = 1
        while not r.play(500, [*press(0, "RESET"), *press(down + first, "START")])["P1"]:
            r.play(500, press(0, "RESET"))
            first += 1
        out["RST = 0 -> first START that counts"] = first
    worst, last_fall = 999, 999
    for kind in ("normal", "short", "long"):
        with Rig() as r:
            r.set(kind)
            c = cycle_of(kind)
            for d in range(c + 60):
                seen = r.play(d + 420, [*press(0, "START"), *press(d, "RESET")])
                if seen["P2"]:
                    worst = min(worst, seen["RST"][0][0] - seen["P2"][-1][0])
                    last_fall = min(last_fall, seen["RST"][0][0] - seen["P3"][-1][1])
    out["last P2 -> RST = 1, smallest"] = worst
    out["falling P3 -> RST = 1, smallest"] = last_fall
    with Rig() as r:
        for kind in ("short", "normal", "long"):
            r.set(kind)
            r.play(400, press(0, "START"))
            r.sim.activity()
            r.play(10 * cycle_of(kind), [])
            out[f"block changes per {kind} cycle"] = sum(r.sim.activity().values()) / 10
            r.play(600, press(0, "RESET"))
        out["most switch-offs of one torch in 30 rt"] = r.sim.burnout()
    return out


if __name__ == "__main__":
    result = measure()
    Path(__file__).with_name("delays.json").write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps(result, indent=1))
