"""Decimal display: value latch, binary to seven-segment conversion and three lamp digits.

Run: python -m modules.display.generate

    ports -> value latch -> div1 -> div2 -> div3 -> units digit
                              \\______\\______\\____-> tens and hundreds digits

The conversion stages are the AND-OR arrays of rsc.pla for the tables in logic.py, stacked in
levels of 8 blocks. router.py generates the wires between them.
"""
from pathlib import Path

from rsc import arch
from rsc.blocks import CLOCKWISE, OPPOSITE, Grid, add, run_wire
from rsc.pla import pla
from rsc.sim import Sim

from .logic import minimise, tables
from .router import route_all

M = arch.DISPLAY
COLUMN = [27 + 4 * i for i in range(8)]  # latch column of each bit
MIDDLE = 43                              # both control lines are fed here, 14 from either end
Z = 10                                   # first row of the latch bank

FAN_ROW = [1, 3, 5, 7, 9, None, 7, 5]    # row in which each V wire moves over to its column

# stage: (clockwise quarter turns, minimum corner)
STAGES = {
    "div1": (2, (28, 0, 19)),
    "div2": (0, (14, 8, 17)),
    "div3": (2, (32, 16, 17)),
    "units": (2, (16, 24, 25)),
    "upper": (2, (8, 32, 14)),
}

# Wiring order that is known to work with this placement. Any other order also ends in a complete
# wiring or an error, but the router then has to find a working order first.
ORDER = """tc uc ta tb ua ug r2_0 td te ud ub tg tf hb r2_1 uf hc ue q1_1 r1_1 r2_2 v7 r1_0 r1_2 q2_1
v6 q2_0 v5 RST r3_2 v2 v3 r3_1 v4 r3_0 v1 q3 v0 h2 q1_0""".split()

# Digit panel: minimum corner of the hundreds digit, each digit 5 wide and 9 high.
PANEL_Y, PANEL_Z, PITCH = 21, 20, 7
# Segment: its lamps as (y, z), and the middle one that gets driven.
SEGMENT = {
    "a": [(8, 1), (8, 2), (8, 3)], "g": [(4, 1), (4, 2), (4, 3)], "d": [(0, 1), (0, 2), (0, 3)],
    "f": [(7, 0), (6, 0), (5, 0)], "b": [(7, 4), (6, 4), (5, 4)],
    "e": [(3, 0), (2, 0), (1, 0)], "c": [(3, 4), (2, 4), (1, 4)],
}


def lamps():
    """{(digit, segment): lamp cells}, digit 0 being the hundreds."""
    return {(k, s): [(0, PANEL_Y + y, PANEL_Z + PITCH * k + z) for y, z in cells]
            for k in range(3) for s, cells in SEGMENT.items()}


def ports():
    return {p.name: M.cell(p) for p in M.ports}


def value_latch(g):
    """Eight locked repeaters. Returns (latched value stubs, RST goal stubs).

    While RST is 1 the latch is open and a comparator subtracts the input away. The delayed RST
    behind the comparator keeps the input at 0 until the latch has closed again.
    """
    for i, x in enumerate(COLUMN):
        start, turn = ports()[f"V{i}"][0][0], FAN_ROW[i]
        if turn is None:
            run_wire(g, [(x, 1, z) for z in range(1, Z + 1)], "south")
        else:
            step = 1 if x > start else -1
            run_wire(g, [(start, 1, z) for z in range(1, turn + 1)], "south")
            # Enough level is kept to need no second repeater down the column.
            level, _ = run_wire(g, [(k, 1, turn) for k in range(start + step, x + step, step)],
                                "east" if step > 0 else "west", 15 - turn, keep_dust=[(x, 1, turn)], reserve=1 + Z - turn)
            run_wire(g, [(x, 1, z) for z in range(turn + 1, Z + 1)], "south", level - 1)
        g.comparator((x, 1, Z + 1), "south")
        g.dust((x, 1, Z + 2))
        g.repeater((x, 1, Z + 3), "south")
        for row in (1, 3):
            g.repeater((x + 1, 1, Z + row), "west")
            g.dust((x + 2, 1, Z + row))
        g.wall_torch((x + 2, 2, Z + 1), "south")
        g.wall_torch((x + 2, 2, Z + 3), "north")
    for x in range(COLUMN[0] + 2, COLUMN[-1] + 3):
        g.dust((x, 3, Z))      # 0 = subtract the input
        g.dust((x, 3, Z + 4))  # 1 = latch open

    # open = P2 AND OUTE: both are inverted onto one line, which is inverted again.
    for name in ("P2", "OUTE"):
        x = ports()[name][0][0]
        for z in range(1, Z + 3):
            g.dust((x, min(z, 5), z))
        g.solid((x, 5, Z + 3))
        g.wall_torch((x, 5, Z + 4), "south")
    for x in range(MIDDLE, ports()["P2"][0][0] + 1):
        g.dust((x, 5, Z + 5))
    g.wall_torch((MIDDLE, 4, Z + 4), "north")
    # ... OR RST
    g.repeater((MIDDLE, 3, Z + 5), "north")

    g.wall_torch((MIDDLE, 3, Z - 1), "south")
    g.solid((MIDDLE, 3, Z - 2))
    for i in range(1, 5):
        g.repeater((MIDDLE + i, 3, Z - 2), "west", delay=4)
    return ([(x, 1, Z + 4) for x in COLUMN],
            [(MIDDLE, 3, Z + 6), (MIDDLE + 5, 3, Z - 2)])


def placed_pla(names, outputs, turns, corner):
    g, ins, outs = pla(names, outputs)
    lo, _ = g.rotated(turns).bounds()
    shift = tuple(c - l for c, l in zip(corner, lo))
    out = Grid()
    out.paste(g.rotated(turns), shift)

    def move(port):
        (x, y, z), travel = port
        for _ in range(turns):
            x, z, travel = -z, x, CLOCKWISE[travel]
        return tuple(a + b for a, b in zip((x, y, z), shift)), travel
    return out, {n: move(p) for n, p in ins.items()}, {n: move(p) for n, p in outs.items()}


def build():
    """(grid, inputs) with inputs {port: (cell, travel direction)}."""
    g, nets = Grid(), {}
    inputs = ports()
    for cell, travel in inputs.values():
        g.repeater(cell, travel)
    v_out, rst = value_latch(g)
    for i in range(8):
        nets[f"v{i}"] = (v_out[i], [])
    nets["RST"] = (add(*inputs["RST"]), rst)

    goals = []
    for stage, (names, rows) in tables().items():
        part, ins, outs = placed_pla(names, minimise(names, rows), *STAGES[stage])
        g.paste(part)
        for n, (cell, travel) in outs.items():
            nets[n] = (add(cell, travel), [])
        goals += [(n, add(cell, OPPOSITE[travel])) for n, (cell, travel) in ins.items()]

    lit = lamps()
    for (digit, s), cells in lit.items():
        for c in cells:
            g.set(c, "redstone_lamp", lit="false")
        if digit == 0:
            source = {"b": "hb", "c": "hc", "f": None}.get(s, "h2")
        else:
            source = "_tu"[digit] + s
        if source:
            _, y, z = cells[1]
            g.repeater((1, y, z), "west")
            goals.append((source, (2, y, z)))
    used = {c for cells in lit.values() for c in cells}
    for y in range(PANEL_Y - 1, PANEL_Y + 10):
        for z in range(PANEL_Z - 1, PANEL_Z + 2 * PITCH + 6):
            if (0, y, z) not in used:
                g.solid((0, y, z), "black_concrete")

    for net, goal in goals:
        nets[net][1].append(goal)
    hi = tuple(s - 1 for s in M.size)
    grid, _ = route_all(g, (2, 0, 1), hi, nets, ORDER)
    return grid, inputs


if __name__ == "__main__":
    grid, inputs = build()
    with Sim(grid) as sim:
        grid = sim.settled_grid()
    path = Path(__file__).with_name("display.schem")
    grid.save(path)
    lo, hi = grid.bounds()
    print(path, "corner", lo, "size", [h - l + 1 for l, h in zip(lo, hi)], "blocks", len(grid.cells))
