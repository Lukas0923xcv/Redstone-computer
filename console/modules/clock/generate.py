"""Clock, start and halt logic, reset. See parts.py for the pieces and README.md for the timing.

One pulse circulates. Behind the stop gate it goes to P1 directly (SHORT) or through the extra
delay of a normal cycle, and from P1 to P2 directly or through the extra delay of LONG. A pulse
stopped by HALT or RESET is gone, and RUN falls. START puts a new one in if RUN is 0.

The generator takes the places of parts and wires from placement.py, which a search program
writes (search/), checks every contact and every signal level, and spreads the requested delays
over the repeaters of five delay lines and the reset line.
"""
import json
import sys
from pathlib import Path

from console import arch
from rsc.sim import Sim

from . import parts
from .layout import Layout, step
from .placement import PLACEMENTS

# Rising edge to rising edge at the ports, in rt. "short" is the P3-P1 of a short cycle.
SPACING = {"P1-P2": 13, "P1-P2 long": 45, "P2-P3": 12, "P3-P1": 70, "P3-P1 short": 42}
W = arch.PULSE
CLEAR = 65          # RST rises at least this long after the last P2
SETTLE = 8          # and this long after the last falling P3
CLOCK_PARTS = {"start": parts.start, "gate": parts.stop_gate, "short": parts.short_gate,
               "normal": parts.normal_gate, "long": parts.long_gate}
LINES = {"l1": ("p3", "j"), "l2": ("l2i", "p1"), "l3": ("p1", "l3o"), "l4": ("l4i", "p2"),
         "l5": ("p2", "p3")}
PORTS = {"START": "st", "RESET": "r0", "HALT": "ha", "SHORT": "sh", "LONG": "lg",
         "P1": "p1", "P2": "p2", "P3": "p3", "RST": "rst", "RUN": "run"}

# Fixed delays of the parts, port repeaters included.
J_TO_P1 = 6         # pulse on net j to P1 of a short cycle
START_TO_P1 = 4 + J_TO_P1
STOP_LAG = 4        # RESET at the port repeater's output to STOP at the stop gate
RESET_TO_A = 3      # to the start of the long reset line
LAST_PASS = 5       # a pulse on j up to this long after RESET may still get through


def delays(spacing=None):
    """{line: rt} for the five loop lines and the reset line."""
    s = {**SPACING, **(spacing or {})}
    if s["P3-P1"] <= s["P3-P1 short"] or s["P1-P2 long"] <= s["P1-P2"]:
        raise ValueError("a normal P3-P1 and a long P1-P2 must be the longer ones")
    extra = s["P3-P1"] - s["P3-P1 short"]
    last_p2 = LAST_PASS + J_TO_P1 + extra + s["P1-P2 long"]
    rst = last_p2 + max(CLEAR, s["P2-P3"] + W + SETTLE)
    # STOP has to outlast the slowest cycle, so that the pulse is surely gone.
    rst = max(rst, last_p2 + s["P2-P3"] + s["P3-P1 short"] - parts.RST_WIDTH)
    return {"l1": s["P3-P1 short"] + 1 - J_TO_P1, "l2": extra - 1, "l3": s["P1-P2"] - 1,
            "l4": s["P1-P2 long"] - s["P1-P2"], "l5": s["P2-P3"],
            "reset": rst - RESET_TO_A - 1}


def assemble(line_delays, placement):
    """Layout with all parts and wires, or ValueError if this placement cannot do it."""
    k = placement["lines"]
    made = {n: f() for n, f in CLOCK_PARTS.items()}
    made |= {n: parts.hairpin(*LINES[n], line_delays[n], k[n]) for n in LINES}
    made["reset"] = parts.reset(line_delays["reset"], k["reset"])
    base = Layout(placement["size"])
    for name, (corner, turns, mirror) in placement["parts"].items():
        p = made[name].moved((0, 0, 0), turns, mirror)
        lo = [min(c[i] for c in p.cells) for i in range(3)]
        base.add(made[name].moved([a - b for a, b in zip(corner, lo)], turns, mirror))
    for name, (x, south) in placement["ports"].items():
        face = placement["size"][2] if south else 0
        base.add(parts.port(PORTS[name], face, name in arch.CLOCK.outs).moved((x, 1, 0)), port=True)
    for net, cells in placement["wires"].items():
        base.add_wire(net, [tuple(map(int, c.split(","))) for c in cells.split()])
    weak = weak_nets(base)
    if weak:
        raise ValueError(f"nets {weak} are open or too long")
    # Inert corners, so that the outer rows belong to the box even where no port is.
    x, _, z = placement["size"]
    for corner in ((0, 0, 0), (x - 1, 0, z - 1)):
        base.cells.setdefault(corner, ("solid",))
    return base


def weak_nets(board):
    """Nets that are not joined, lose their level, or cannot hold back the SHORT gate."""
    levels = {n: board.levels(n) for n in board.nets}
    weak = [n for n, l in levels.items() if min(l.values()) < 1]
    for p, what in board.cells.items():
        rear = step(p, what[1], -1) if what[0] == "comparator" else None
        if rear in levels["sh"]:
            for net in ("ha", "np"):
                side = max(l for c, l in levels[net].items() if sum(abs(a - b) for a, b in zip(c, p)) == 1)
                if side < levels["sh"][rear]:
                    weak.append(net)
    return weak


def build(spacing=None):
    """Returns (grid, inputs, outputs) in the module's own coordinates."""
    need, problems = delays(spacing), []
    for placement in PLACEMENTS:             # smallest first
        try:
            board = assemble(need, placement)
        except ValueError as e:
            problems.append(str(e))
            continue
        x, south = {n: p[0] for n, p in placement["ports"].items()}, placement["ports"]
        cell = {n: ((x[n], 1, placement["size"][2] - 1 if south[n][1] else 0)) for n in x}
        def travel(n):
            return "south" if south[n][1] == (n in arch.CLOCK.outs) else "north"
        ins = {n: (cell[n], travel(n)) for n in arch.CLOCK.ins}
        outs = {n: (cell[n], travel(n)) for n in arch.CLOCK.outs}
        return board.grid(), ins, outs
    raise ValueError(f"no placement fits this spacing: {problems}")


def at_rest(grid):
    with Sim(grid) as sim:
        return sim.settled_grid()


if __name__ == "__main__":
    grid, inputs, outputs = build()
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("clock.schem")
    at_rest(grid).save(path)
    print(path, "box", [h - l + 1 for l, h in zip(*grid.bounds())], "blocks", len(grid.cells))
    print(json.dumps({n: c for n, (c, _) in {**inputs, **outputs}.items()}))
