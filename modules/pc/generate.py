"""Program counter and branching. Run: python -m modules.pc.generate

Every bit is a slice on the lowest layer, flowing south:

    E    = PC | carry             carry = NOT nc, nc is a lane shared by all slices
    INC  = E & nc[i+1]            nc[i+1] = nc[i] | NOT PC, so this equals PC xor carry
    NEXT = INC & NOT TAKE | T & TAKE
    next-PC latch (open while P1), then a gate that passes 0 while RST = 1

and a PC latch next to the output ports (open while P3 or RST).

    y=7  bus running north: T from the ports, NOT PC from the PC latches
    y=5  distribution tracks (north), branch logic (south-west), PC latches (south-east)
    y=3  lanes across the slices, tracks from the slices to the PC latches
    y=1  slices

A layer reaches the one below through a torch hanging off its support block (inverts), the one
above through a torch standing on a block (inverts), or through a dust staircase.
"""
from pathlib import Path
from types import SimpleNamespace

from rsc import arch
from rsc.blocks import Grid
from rsc.sim import Sim

BITS = 6
MODULE = arch.MODULES["pc"]
LAST_Z = MODULE.size[2] - 1   # row of the ports

FIRST_SLICE, SLICE = 4, 7     # x of the T column of bit 0, slice pitch
INC = 4                       # the increment column is this far east of the T column
ZC = 17                       # row of the carry lane; every other slice row is relative to it
TRACKS = [13, 11, 9, 7, 5, 3, 1]  # distribution rows, nearest to the slices first
Q_ROWS = [ZC + 11, ZC + 13, ZC + 15, ZC + 17]
LATCH_X = [26, 30, 32, 36, 38, 42]  # PC latches in mirrored pairs around a shared lock dust
LATCH_Z = 38
TURN_Z = [44, 42, 40, 40, 40, 41]   # row where an output moves over to its port column
TAKE_X = 24                         # where the TAKE trunk crosses the slices


def port_x(name):
    return MODULE.port(name).x


def line(*corners):
    """All cells on a path through the corners, each leg along x or z on one level."""
    out = [corners[0]]
    for end in corners[1:]:
        while out[-1] != end:
            out.append(tuple(a + (b > a) - (b < a) for a, b in zip(out[-1], end)))
    return out


def route(g, cells, strength=15, taps=(), final=1):
    """Dust along a path that may turn and climb, with repeaters on straight level cells.

    strength is the level at the first cell, final the least level allowed on the last one.
    Returns (level of each cell, repeaters used).
    """
    repeaters, taps = {}, set(taps)

    def step(i):
        return tuple(b - a for a, b in zip(cells[i - 1], cells[i]))

    def fits(i):
        return (0 < i < len(cells) - 1 and cells[i] not in taps and step(i) == step(i + 1)
                and step(i)[1] == 0)

    while True:
        level, bad, levels = strength + 1, None, {}
        for i in range(len(cells)):
            level = 16 if i in repeaters else level - 1
            levels[cells[i]] = min(level, 15)
            if level < (final if i == len(cells) - 1 else 1):
                bad = i
                break
        if bad is None:
            break
        spot = next((k for k in range(bad, max(repeaters, default=0), -1) if fits(k)), None)
        if spot is None:
            raise ValueError(f"no room for a repeater before {cells[bad]}")
        repeaters[spot] = {(1, 0, 0): "east", (-1, 0, 0): "west",
                           (0, 0, 1): "south", (0, 0, -1): "north"}[step(spot)]
    for i, c in enumerate(cells):
        if i in repeaters:
            g.repeater(c, repeaters[i])
        else:
            g.dust(c)
    return levels, len(repeaters)


def pack(spans, rows, gap=3):
    """{name: row} so that spans (lo, hi) on one row stay apart. Earlier names choose first."""
    used, out = {r: [] for r in rows}, {}
    for name, (lo, hi) in spans.items():
        row = next(r for r in rows if all(hi + gap <= a or b + gap <= lo for a, b in used[r]))
        used[row].append((lo, hi))
        out[name] = row
    return out


def via_up(g, x, y, z):
    """Block, torch, block: the upper block is powered while the lower one is not."""
    g.solid((x, y, z))
    g.torch((x, y + 1, z))
    g.solid((x, y + 2, z))


def side_gate(g, x, z, side, lane_z):
    """Comparator that passes its input south while the lane above is 1."""
    g.comparator((x, 1, z), "south")
    g.dust((x + side, 1, z))
    g.wall_torch((x + side, 2, z), "south" if z > lane_z else "north")


def distribution(g, a_x, b_x):
    """Bus lines (y=7) to the slice columns (y=3). Two inversions, so the polarity stays."""
    nets = {f"T{i}": (port_x(f"T{i}") + 1, a_x[i], ZC - 3) for i in range(BITS)}
    nets |= {f"PC{i}": (port_x(f"PC{i}") + 1, b_x[i], ZC - 2) for i in range(BITS)}
    rows = pack({n: (min(s, c), max(s, c)) for n, (s, c, _) in nets.items()}, TRACKS)
    for name, (start, column, stop) in nets.items():
        z, bus_x = rows[name], start - 1
        if name[0] == "T":
            cells = [(bus_x, 5, LAST_Z - 1), (bus_x, 6, LAST_Z - 2)]
            first = LAST_Z - 3
        else:
            g.torch((bus_x, 6, LAST_Z - 1))
            g.solid((bus_x, 7, LAST_Z - 1))
            cells, first = [], LAST_Z - 2
        route(g, cells + line((bus_x, 7, first), (bus_x, 7, z)))
        g.wall_torch((start, 6, z), "east")
        route(g, line((start, 5, z), (column, 5, z)))
        g.wall_torch((column, 4, z + 1), "south")
        cells = line((column, 3, z + 1), (column, 3, stop))
        if name[0] == "T":
            cells += [(column, 2, ZC - 2), (column, 1, ZC - 1)]
        route(g, cells)


def carry_lane(g, b_x):
    """nc[0] = 0 at the west end; every slice ORs in its NOT PC behind a repeater."""
    start = b_x[0] - 2
    for x in b_x:
        route(g, line((start, 3, ZC), (x - 2, 3, ZC)))
        g.repeater((x - 1, 3, ZC), "east")
        g.repeater((x, 3, ZC - 1), "south")
        start = x
    route(g, line((start, 3, ZC), (start + 1, 3, ZC)))


def bit_slice(g, a, b):
    """Slice with the target in column a and the increment in column b."""
    # E = PC | carry. The carry into bit 0 is always 1, so its slice does not need PC.
    if a != FIRST_SLICE:
        g.wall_torch((b + 1, 2, ZC - 2), "east")
        g.dust((b + 1, 1, ZC - 2))
    g.wall_torch((b - 2, 2, ZC - 1), "north")
    for c in ((b - 2, 1, ZC - 1), (b - 1, 1, ZC - 1), *line((b, 1, ZC - 2), (b, 1, ZC))):
        g.dust(c)
    side_gate(g, b, ZC + 1, 1, ZC)
    g.dust((b, 1, ZC + 2))
    side_gate(g, b, ZC + 3, 1, ZC + 2)
    # target
    g.repeater((a, 1, ZC), "south")
    g.dust((a, 1, ZC + 1))
    g.dust((a, 1, ZC + 2))
    side_gate(g, a, ZC + 3, 1, ZC + 4)
    for c in ((b, 1, ZC + 4), (a, 1, ZC + 4), *line((b, 1, ZC + 5), (a, 1, ZC + 5)), (a, 1, ZC + 6)):
        g.dust(c)
    # next-PC latch
    g.repeater((a, 1, ZC + 7), "south")
    g.repeater((a - 1, 1, ZC + 7), "east")
    g.dust((a - 2, 1, ZC + 7))
    g.wall_torch((a - 2, 2, ZC + 7), "south")
    g.dust((a, 1, ZC + 8))
    side_gate(g, a, ZC + 9, 1, ZC + 8)


def pc_latches(g, a_x):
    """From the slices up to the PC latches, and on to the output ports."""
    rows = pack({i: (a_x[i], LATCH_X[i]) for i in (0, 1, 3, 2, 4, 5)}, Q_ROWS)
    for i, (a, s) in enumerate(zip(a_x, LATCH_X)):
        z, p = rows[i], port_x(f"PC{i}")
        if z > ZC + 10:
            route(g, line((a, 1, ZC + 10), (a, 1, z - 1)))
        via_up(g, a, 1, z)
        route(g, line((a + 1, 3, z), (s - 1, 3, z)))
        via_up(g, s, 3, z)
        route(g, line((s, 5, z + 1), (s, 5, LATCH_Z - 1)))
        g.repeater((s, 5, LATCH_Z), "south")
        towards = -1 if i % 2 else 1
        g.repeater((s + towards, 5, LATCH_Z), "east" if i % 2 else "west")
        turn = TURN_Z[i]
        _, used = route(g, line((s, 5, LATCH_Z + 1), (s, 5, turn), (p, 5, turn), (p, 5, LAST_Z - 2)))
        assert used == 0
        g.solid((p, 5, LAST_Z - 1))


def pc_strobe(g):
    """NOT (P3 | RST) onto the lock dust between each pair of PC latches."""
    x, z = port_x("P3"), LAST_Z - 1
    g.dust((port_x("RST"), 5, z))
    g.repeater((x + 1, 5, z - 1), "west")
    row = z - 3
    _, used = route(g, [(x, 5, z), (x, 5, z - 1), (x, 4, z - 2), *line((x, 3, row), (15, 3, row))])
    assert used == 0
    g.solid((16, 3, row))
    g.wall_torch((17, 3, row), "east")
    locks = [(LATCH_X[i] + 2, 3, LATCH_Z - 2) for i in (0, 2, 4)]
    # One repeater is all the delay budget leaves. The block behind it passes the full level on,
    # which buys the one cell that dust alone would be short of.
    z, mid = LATCH_Z - 2, LATCH_X[0]
    _, used = route(g, line((18, 3, row), (19, 3, row), (19, 3, z), (mid - 1, 3, z)))
    g.repeater((mid, 3, z), "east")
    g.solid((mid + 1, 3, z))
    levels, more = route(g, line(locks[0], locks[-1]), taps=locks, final=3)
    assert used + more == 0
    for (x, _, z) in locks:
        g.dust((x, 4, z + 1))
        g.dust((x, 5, z + 2))


def lanes(g, a_x, b_x):
    front = LAST_Z - 1
    # P1, not inverted
    z = ZC + 6
    x = port_x("P1")
    taps = [(a - 2, 3, z) for a in a_x]
    _, used = route(g, [*line((x, 5, front), (x, 5, front - 1), (x - 1, 5, front - 1), (x - 1, 5, z + 2)),
                        (x - 1, 4, z + 1), *line((x - 1, 3, z), taps[-1])], taps=taps)
    assert used <= 3  # the hold time of the next-PC latch depends on it

    # NOT RST. Slow on purpose: the PC latches must close before the gates open again.
    z, x = ZC + 8, port_x("RST")
    route(g, line((x, 5, front - 1), (x, 5, z + 10)))
    g.repeater((x, 5, z + 9), "north", delay=4)
    route(g, line((x, 5, z + 8), (x, 5, z)))
    g.wall_torch((x - 1, 4, z), "west")
    route(g, line((x - 1, 3, z), (a_x[-1] + 1, 3, z)), taps=[(a + 1, 3, z) for a in a_x])

    # TAKE = JMP | Z & BZ | C & BC. The JMP line is the collector.
    for flag, cond, z in (("Z", "BZ", 41), ("C", "BC", 39)):
        f, c = port_x(flag), port_x(cond)
        for px in (f, c):
            route(g, line((px, 5, front), (px, 5, z)))
            g.wall_torch((px + 1, 4, z), "east")
        route(g, line((f + 1, 3, z), (c + 1, 3, z)))
    jx, join = port_x("JMP"), 37
    for c in (*line((jx - 3, 3, 40), (jx - 3, 3, join), (jx - 2, 3, join)), (jx + 1, 3, 38)):
        g.dust(c)
    via_up(g, jx - 1, 3, join)
    via_up(g, jx + 1, 3, join)
    turn, branch, end = ZC + 10, ZC + 6, ZC + 2
    levels, _ = route(g, line((jx, 5, front), (jx, 5, join)))
    trunk = line((jx, 5, join - 1), (jx, 5, turn), (TAKE_X, 5, turn), (TAKE_X, 5, end))
    # JMP is the weakest source: the other two enter the line at full strength at its end.
    levels, _ = route(g, trunk, levels[jx, 5, join] - 1, taps=[(TAKE_X, 5, branch)])

    def lane(z, root, level, taps):
        for far in (min(taps), max(taps)):
            route(g, line((root, 3, z), (far, 3, z)), level, taps=[(t, 3, z) for t in taps])

    z = ZC + 4
    g.dust((TAKE_X - 1, 5, branch))
    g.dust((TAKE_X - 2, 5, branch))
    g.dust((TAKE_X - 2, 4, branch - 1))
    lane(z, TAKE_X - 2, levels[TAKE_X, 5, branch] - 4, [a + 1 for a in a_x])
    z = ZC + 2
    g.wall_torch((TAKE_X + 1, 4, z), "east")
    lane(z, TAKE_X + 1, 15, [b + 1 for b in b_x])


def build():
    """(grid, input ports, output ports); ports are {name: (cell, travel direction)}."""
    g = Grid()
    a_x = [FIRST_SLICE + SLICE * i for i in range(BITS)]
    b_x = [a + INC for a in a_x]
    inputs, outputs = {}, {}
    for p in MODULE.ports:
        cell, travel = MODULE.cell(p)
        g.repeater(cell, travel)
        (inputs if p.dir == "in" else outputs)[p.name] = (cell, travel)
    distribution(g, a_x, b_x)
    carry_lane(g, b_x)
    for a, b in zip(a_x, b_x):
        bit_slice(g, a, b)
    pc_latches(g, a_x)
    pc_strobe(g)
    lanes(g, a_x, b_x)
    # Placed locked and empty, so that the module comes up with PC = 0.
    p = probes()
    for latch, lock in ((p.next_latch, p.next_lock), (p.pc_latch, p.pc_lock)):
        for c in latch:
            g.cells[c][1]["locked"] = "true"
        for c in lock:
            g.cells[c][1]["powered"] = "true"
    return g, inputs, outputs


def probes():
    """Cells inside the module that the tests watch."""
    a_x = [FIRST_SLICE + SLICE * i for i in range(BITS)]
    return SimpleNamespace(
        next_latch=[(a, 1, ZC + 7) for a in a_x],
        next_lock=[(a - 1, 1, ZC + 7) for a in a_x],
        next_input=[(a, 1, ZC + 6) for a in a_x],
        pc_latch=[(s, 5, LATCH_Z) for s in LATCH_X],
        pc_lock=[(s + (-1 if i % 2 else 1), 5, LATCH_Z) for i, s in enumerate(LATCH_X)],
        pc_input=[(s, 5, LATCH_Z - 1) for s in LATCH_X])


if __name__ == "__main__":
    grid, _, _ = build()
    with Sim(grid) as sim:
        grid = sim.settled_grid()
    path = Path(__file__).with_name("pc.schem")
    grid.save(path)
    print(path, "size", [h - l + 1 for l, h in zip(*grid.bounds())], "blocks", len(grid.cells))
