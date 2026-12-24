"""Register file: r1..r7 with two read ports, plus the write-back latch.

Storage exists twice, one layer per read port, and both layers are written together. A bit is
a repeater held by a second repeater from the side. It stores the inverted bit, so one torch
per bit both selects and inverts it on the way to the output line:

    z+0  read lane r above, output torch hanging below    out line, 2 under the cell
    z+1  m = stored OR NOT r
    z+2  latch <- lock
    z+3  data tap, write lane w above

Dust planes (y), all wires in a plane are at least 2 apart:

     1  D from the ports, write-back latch, then along z under the array to the back wall
     3  P1 and reset lanes over the write-back latch; A on its way to the ports
     5  layer A output lines        11  layer B output lines
     7  layer A cells, AND lines    13  layer B cells, AND lines
     9  layer A word lanes, literals 15 layer B word lanes, literals
    11  not-reset line for layer A  17  not-reset line for layer B

Reset opens every write latch and forces the data to 0. The data path is delayed so that the
latches have closed again before the forced 0 is released.
"""
from pathlib import Path

from rsc import arch
from rsc.blocks import Grid, add
from rsc.sim import Sim

WORDS = range(1, 8)
BITS = range(8)
ROW0, WORD = 20, 5              # first read lane, rows per word
CELL_A, CELL_B = 7, 13          # dust height of the two storage layers
ARRAY_X = 37
BACK = ROW0 + WORD * len(WORDS)  # 55, the last row of the box
GATE_X = 35                     # torches that turn an AND line into a word lane
FIRST_TAP = 11                  # row where a literal branches off to its inverter
WB_ROW = 21                     # write-back latch
RESET_DELAY = 12                # rt added to the data path of the reset

DATA_X = [ARRAY_X + 8 * (b // 2) + 6 * (b % 2) for b in BITS]
CELL_X = [ARRAY_X + 8 * (b // 2) + 1 + 4 * (b % 2) for b in BITS]
LOCK_X = [ARRAY_X + 8 * p + 3 for p in range(4)]

STEP = {(0, -1): "north", (0, 1): "south", (-1, 0): "west", (1, 0): "east"}


def path(start, *legs):
    """Cells from start through legs (dx, dy, dz). A leg with both a horizontal and a vertical
    part is a staircase, so both parts must then have the same length."""
    cells = [start]
    for leg in legs:
        n = max(map(abs, leg))
        assert all(abs(v) in (0, n) for v in leg)
        for _ in range(n):
            cells.append(tuple(c + (v > 0) - (v < 0) for c, v in zip(cells[-1], leg)))
    return cells


def ladder(base, side, height):
    """Cells of a dust ladder up from base, alternating between base and base + side."""
    return [(base[0] + side[0] * (i % 2), base[1] + i, base[2] + side[1] * (i % 2))
            for i in range(height + 1)]


def route(g, cells, level=15, sources=(), keep=(), need=None, delays=None, block="stone"):
    """Lay dust along any path, with repeaters on straight flat cells as late as possible.

    level    strength at the first cell, None if only `sources` feed the wire
    sources  cells that a torch sets to 15; keep: cells that must stay dust
    need     {cell: lowest level allowed there}, 1 for all others
    delays   {cell: delay} for extra repeaters
    Returns {cell: weakest level}.
    """
    delays, need = dict(delays or {}), dict(need or {})
    fixed = set(sources) | set(keep)

    def heading(i):
        if not 0 < i < len(cells) - 1:
            return None
        a, b, c = cells[i - 1:i + 2]
        if a[1] != b[1] or b[1] != c[1]:
            return None
        d = STEP.get((b[0] - a[0], b[2] - a[2]))
        return d if d == STEP.get((c[0] - b[0], c[2] - b[2])) else None

    chosen = {i for i, c in enumerate(cells) if c in delays}
    while True:
        levels, now, bad = {}, None if level is None else level + 1, None
        for i, c in enumerate(cells):
            if i in chosen:
                now = 16
                levels[c] = 15
                continue
            now = None if now is None else now - 1
            if c in sources:
                now = 15 if now is None else min(now, 15)
            levels[c] = now
            if now is not None and now < need.get(c, 1):
                bad = i
                break
        if bad is None:
            break
        spot = next((k for k in range(bad, max(chosen, default=0), -1)
                     if cells[k] not in fixed and heading(k)), None)
        if spot is None:
            raise ValueError(f"no room for a repeater before {cells[bad]}")
        chosen.add(spot)
    for i, c in enumerate(cells):
        if i in chosen:
            g.repeater(c, heading(i), delays.get(c, 1), block=block)
        else:
            g.dust(c, block)
    return levels


def climb(g, base, height, level=15):
    """Ladder for a signal arriving at `base` (y = 1) from the north. Every odd height is
    reached in the row two south of base, where the signal can leave to the south."""
    x, y, z = base
    for i, c in enumerate([base] + ladder((x, y + 1, z + 1), (0, 1), height - 1)):
        g.dust(c, "glass")
    return level - height


def ports():
    m = arch.REGFILE
    pins = {p.name: (*m.cell(p), p.dir) for p in m.ports}
    return ({n: (c, d) for n, (c, d, way) in pins.items() if way == "in"},
            {n: (c, d) for n, (c, d, way) in pins.items() if way == "out"})


def word_rows(word):
    """(read lane, write lane) of a register."""
    z = ROW0 + WORD * (word - 1)
    return z, z + 3


def storage(g, yc):
    """Cells, word lanes and output lines of one layer, up to the output line's last cell."""
    for word in WORDS:
        zr, zw = word_rows(word)
        for b in BITS:
            xd, xc = DATA_X[b], CELL_X[b]
            for z in (zw + 1, zw, zw - 1, zr):
                if z < BACK - 1:        # the back wall's repeater sits in the last one
                    g.dust((xd, yc, z))
            g.repeater((xd, yc, zr + 1), "north")   # keeps m apart from the data column
            g.dust((xc, yc, zw))
            g.repeater((xc, yc, zw - 1), "north")
            g.dust((xc, yc, zr + 1))
            g.repeater((xc + (1 if b % 2 == 0 else -1), yc, zw - 1), "west" if b % 2 == 0 else "east")
            g.wall_torch((xc, yc - 1, zr), "north")
        for x in LOCK_X:
            g.dust((x, yc, zw - 1))
        for z, taps, row, away in ((zr, CELL_X, zr + 1, "south"), (zw, LOCK_X, zw - 1, "north")):
            g.solid((GATE_X, yc, z))
            g.torch((GATE_X, yc + 1, z))
            g.solid((GATE_X, yc + 2, z))
            route(g, path((GATE_X + 1, yc + 2, z), (taps[-1] - GATE_X - 1, 0, 0)),
                  keep=[(x, yc + 2, z) for x in taps], block="blue_concrete")
            for x in taps:
                g.wall_torch((x, yc + 1, row), away)


def out_lines(g, yc, tails, block):
    """Output lines; tails[b] are the legs from (cell x, yc - 2, ROW0) to the port."""
    zs = [word_rows(w)[0] for w in WORDS]
    for b in BITS:
        x, y = CELL_X[b], yc - 2
        cells = path((x, y, zs[-1]), (0, 0, ROW0 - zs[-1]), *tails[b])
        assert cells[-1][1:] == (1, 1), cells[-1]
        route(g, cells, None, sources=[(x, y, z) for z in zs], block=block)


def and_lines(g, yc, read_cols, write_cols, enables):
    """One NAND line per word lane, tapped from the literal lines above it.

    read_cols / write_cols: [(x of the true line, x of the inverted line)] per address bit
    Returns {literal x: [rows with a tap]}.
    """
    taps = {}
    for word in WORDS:
        zr, zw = word_rows(word)
        for z, cols, extra in ((zr, read_cols, []), (zw, write_cols, enables)):
            xs = sorted([cols[i][0 if word >> i & 1 else 1] for i in range(3)] + extra)
            for x in xs:
                taps.setdefault(x, []).append(z)
                g.wall_torch((x + 1, yc + 1, z), "east")
            route(g, path((xs[0] + 1, yc, z), (GATE_X - 2 - xs[0], 0, 0)), None,
                  sources=[(x + 1, yc, z) for x in xs], block="orange_concrete")
    return taps


def invert_south(g, corner, block):
    """Inverter for a wire that arrives at corner sideways; returns the first inverted cell.

    The second dust is needed: dust only powers a block it points at, and the corner has to
    connect to another dust in the south to turn that way."""
    x, y, z = corner
    g.dust(corner, block)
    g.dust((x, y, z + 1), block)
    g.solid((x, y, z + 2))
    g.wall_torch((x, y, z + 3), "south")
    return x, y, z + 4


def literal(g, start, legs, col, inverse, y, taps):
    """From a repeater after the ladder to the literal line, and its inverted twin."""
    g.repeater(start, "south", block="lime_concrete")
    first = add(start, "south")
    cells = path(first, *legs)
    x, _, z = cells[-1]
    assert x == col
    split = (col, y, FIRST_TAP)
    last = max(taps[col])
    route(g, cells + path((x, y, z + 1), (0, 0, last - z - 1)),
          keep=[split] + [(x, y, t) for t in taps[col]],
          need={} if inverse is None else {split: 5}, block="lime_concrete")
    if inverse is None:
        return
    step = 1 if inverse > col else -1
    g.dust((col + step, y, FIRST_TAP), "lime_concrete")
    first = invert_south(g, (inverse, y, FIRST_TAP), "lime_concrete")
    route(g, path(first, (0, 0, max(taps[inverse]) - first[2])),
          keep=[(inverse, y, t) for t in taps[inverse]], block="green_concrete")


def decoders(g, px):
    ya, yb = CELL_A + 2, CELL_B + 2
    write = [(15, 13), (17, 19), (21, 23)]
    enables = [25, 27]
    read_a, read_b = [(3, 1), (7, 5), (11, 9)], [(3, 1), (5, 7), (9, 11)]
    taps_a = and_lines(g, CELL_A, read_a, write, enables)
    taps_b = and_lines(g, CELL_B, read_b, write, enables)
    names = ["R0", "R1", "R2", "RD0", "RD1", "RD2", "RWE", "P2"]
    # Row in which each line steps sideways; lines that step past others go first.
    jog = {"R0": 5, "R1": 7, "R2": 9, "RD2": 9, "RWE": 7, "P2": 5}
    for port, height in [(f"RA{i}", ya) for i in range(3)] + [(f"RB{i}", yb) for i in range(3)] \
            + [(n, yb) for n in names[3:]]:
        climb(g, (px[port], 1, 1), height - 1)
    for y, reg, read, taps in ((ya, "RA", read_a, taps_a), (yb, "RB", read_b, taps_b)):
        for i, n in enumerate(names):
            x = px[n.replace("R", reg) if i < 3 else n]
            col, inv = (read + write + [(e, None) for e in enables])[i]
            row = jog.get(n, FIRST_TAP - 2)
            literal(g, (x, y, 4), [(0, 0, row - 5), (col - x, 0, 0)], col, inv, y, taps)


def write_back(g, px):
    """D ports, latch, inverter, reset gate and the ladders on the back wall."""
    for b in BITS:
        xd, xp, row = DATA_X[b], px[f"D{b}"], 5 + 2 * b
        route(g, path((xp, 1, 1), (0, 0, row - 1), (xd - xp, 0, 0), (0, 0, WB_ROW - 1 - row)),
              block="cyan_concrete")
        g.repeater((xd, 1, WB_ROW), "south")
        side = 1 if b % 2 == 0 else -1
        g.repeater((xd + side, 1, WB_ROW), "west" if side == 1 else "east")
        g.dust((xd + 2 * side, 1, WB_ROW))
        g.dust((xd, 1, WB_ROW + 1))
        g.solid((xd, 1, WB_ROW + 2))
        g.wall_torch((xd, 1, WB_ROW + 3), "south")
        first = WB_ROW + 4
        route(g, path((xd, 1, first), (0, 0, BACK - 2 - first)), None,
              sources=[(xd, 1, first), (xd, 1, first + 1)], block="cyan_concrete")
        g.repeater((xd, 1, BACK - 1), "south")
        for c in ladder((xd, 1, BACK), (side, 0), CELL_B - 1):
            g.dust(c, "glass")
        for yc in (CELL_A, CELL_B):
            g.repeater((xd, yc, BACK - 1), "north")
    for x in LOCK_X:
        g.dust((x, 1, WB_ROW))
    lane = WB_ROW - 1
    route(g, path((px["P1"], 1, 1), (0, 2, 2), (0, 0, lane - 3), (LOCK_X[-1] - px["P1"], 0, 0)),
          keep=[(x, 3, lane) for x in LOCK_X], block="yellow_concrete")
    for x in LOCK_X:
        g.wall_torch((x, 2, WB_ROW), "south")


def reset(g, x):
    red = "red_concrete"
    climb(g, (x, 1, 1), 10)
    # Data: delayed, inverted, then a torch over every data line behind the write-back latch.
    lane = WB_ROW + 4
    delays = {(x, 5, 6 + 2 * i): 4 for i in range(RESET_DELAY // 4)}
    route(g, path((x, 5, 4), (0, 0, 18), (0, -2, 2), (0, 0, lane - 24), (3, 0, 0)), 10,
          delays=delays, block=red)
    g.solid((x + 4, 3, lane))
    g.wall_torch((x + 5, 3, lane), "east")
    route(g, path((x + 6, 3, lane), (DATA_X[-1] - x - 6, 0, 0)),
          keep=[(xd, 3, lane) for xd in DATA_X], block=red)
    for xd in DATA_X:
        g.wall_torch((xd, 2, lane + 1), "south")
    # Write lanes: a not-reset line above each layer, with a torch over every write lane.
    g.repeater((x, 11, 4), "south", block=red)
    row = route(g, path((x, 11, 5), (GATE_X - x, 0, 0)), block=red)
    up = GATE_X - 2
    for c in ladder((up, 12, 6), (0, 1), 5):
        g.dust(c, "glass")
    assert row[up, 11, 5] > 7
    g.repeater((up, 17, 8), "south", block=red)
    for c in ((up, 17, 9), (up + 1, 17, 9)):
        g.dust(c, red)
    for y, z in ((CELL_A + 4, 5), (CELL_B + 4, 9)):
        first = invert_south(g, (GATE_X, y, z), red)
        rows = [word_rows(w)[1] for w in WORDS]
        route(g, path(first, (0, 0, rows[-1] - first[2])),
              keep=[(GATE_X, y, r) for r in rows], block=red)
        for r in rows:
            g.wall_torch((GATE_X + 1, y - 1, r), "east")


def build():
    """Returns (grid, input ports, output ports) like the other generators."""
    g = Grid()
    ins, outs = ports()
    px = {n: c[0] for n, (c, _) in {**ins, **outs}.items()}
    for cell, travel in [*ins.values(), *outs.values()]:
        g.repeater(cell, travel)
    storage(g, CELL_A)
    storage(g, CELL_B)
    decoders(g, px)
    write_back(g, px)
    reset(g, px["RST"])

    tails = []
    for b in BITS:  # A runs at y = 3, below B's staircases and above the D wires
        dx, row = px[f"A{b}"] - CELL_X[b], 19 - 2 * b
        if b == 0:  # still at y = 5 here, because the P1 lane is next to this row
            tails.append([(0, 0, -1), (dx, 0, 0), (0, -2, -2), (0, 0, -14), (0, -2, -2)])
        else:
            tails.append([(0, -2, -2), (0, 0, row - 18), (dx, 0, 0), (0, 0, 3 - row), (0, -2, -2)])
    out_lines(g, CELL_A, tails, "magenta_concrete")
    tails = []
    for b in BITS:
        row = 13 + 2 * min(b, 7 - b)
        tails.append([(0, 0, row - ROW0), (px[f"B{b}"] - CELL_X[b], 0, 0), (0, 0, 11 - row),
                      (0, -10, -10)])
    out_lines(g, CELL_B, tails, "purple_concrete")
    return g, ins, outs


def storage_cells():
    """The repeater of every stored bit, both layers."""
    return [(x, y, word_rows(w)[1] - 1) for y in (CELL_A, CELL_B) for w in WORDS for x in CELL_X]


def at_rest():
    """The module at rest with all registers 0.

    Settling a fresh grid leaves random contents, because the write lanes are still switching
    on. The cells hold inverted bits, so they are set once everything is quiet and locked.
    """
    with Sim(build()[0]) as sim:
        grid = sim.settled_grid()
    for c in storage_cells():
        assert grid.cells[c][1]["locked"] == "true"
        grid.cells[c][1]["powered"] = "true"
    with Sim(grid) as sim:
        return sim.settled_grid()


if __name__ == "__main__":
    grid = at_rest()
    target = Path(__file__).with_name("regfile.schem")
    grid.save(target)
    print(target, "size", [h - l + 1 for l, h in zip(*grid.bounds())], "blocks", len(grid.cells))
