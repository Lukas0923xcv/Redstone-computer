"""Storage array: seven registers in two copies, one per read port, with the address decoders
on top of the cells.

One bit of one copy is a tile of 6 x 5 blocks (x, z), here with the levels above the tile's floor:

    x+0  data line, level 1, along z            x+2  latch, m, gate block, read torch
    x+1  d: branch of the data line, level 2    x+3  lock of the latch, travels west
    x+4  output line, level 1, along z          x+5  free (repeaters of the write lines)

    row 0  read torch on the gate block, s: dust beside it, one step above the output line
    row 1  read line, level 3, along x over the gate block
    row 2  m: dust behind the latch, points at the gate block
    row 3  latch, lock, and the write line's branch over the block behind the lock
    row 4  write line, level 3, along x; it steps over d on level 4

The cell holds the inverted bit. The gate block is powered by m or by the read line, so the torch
is lit for a stored 1 in the register whose read line is off. Both kinds of word line are the
NAND of the address lines on level 5 above them: a torch hangs off the address line's block.
Both copies are always written together, so only the upper one has address lines for writing.

The write line lies on the block behind the latch, so that block is powered while the latch is
locked. The latch has delay 2 and the lock closes after 1, so this never gets into the cell.

The second copy starts at the level of the first copy's address lines, in the columns between them.
"""
WORDS = range(1, 8)
BITS = range(8)
TILE, ROWS, LAYER = 6, 5, 5      # x per bit, z per word, y per copy
LENGTH = ROWS * len(WORDS)
GAP = 4                          # extra columns between bits 3 and 4, for P1 and RST
CUT, READ_ROW, M_ROW, LATCH_ROW, WRITE_ROW = range(5)


def column(c):
    """x of a column of the tiles, with the gap."""
    return c + GAP * (c >= TILE * 4)


# Address lines, {column: (column of the torch, address bit, value it stands for)}. The torches of
# one kind stand close enough together for one stretch of dust without repeaters.
WRITE = {15: (16, 2, 1), 17: (16, 2, 0), 21: (22, 1, 1), 23: (22, 1, 0), 25: (26, 0, 0), 27: (26, 0, 1)}
READ = {31: (32, 0, 1), 33: (32, 0, 0), 37: (38, 1, 1), 39: (38, 1, 0), 43: (44, 2, 1), 45: (44, 2, 0)}
LINK = column(TILE * 4) - GAP      # column where the lower copy gets its write lines
OUT_LEVEL = 13                   # least level at the south end of an output line
# Row where each address line starts: at its last torch, or a little further south
START = {**{c: LENGTH - 1 if v else LENGTH - 5 for c, (_, _, v) in WRITE.items()},
         **{c: LENGTH - 4 if v else LENGTH - 6 for c, (_, _, v) in READ.items()}}


def line(g, cells, travel, level=15, keep=(), spots=None, need=1, end=1):
    """Dust with repeaters where the level would fall below `need`, as late as possible.

    level  strength at the first cell; keep: cells that must stay dust
    spots  the only cells where a repeater may be, None for all; end: level for the last cell
    Returns [level per cell]."""
    def fits(c):
        return c not in keep and (spots is None or c in spots)

    chosen = set()
    while True:
        levels, now = [], level + 1
        for i, c in enumerate(cells):
            now = 16 if i in chosen else now - 1
            levels.append(min(now, 15))
            if now < (max(need, end) if c == cells[-1] else need):
                break
        else:
            break
        chosen.add(next(k for k in range(i, max(chosen, default=-1), -1) if fits(cells[k])))
    for i, c in enumerate(cells):
        if i in chosen:
            g.repeater(c, travel)
        else:
            g.dust(c)
    return levels


def word_line(g, height, row, x0, sources, first, last, spots, bumps, least=1):
    """Line along x from first to last. The torches at `sources`, a list of them per address bit,
    feed a middle stretch without repeaters; from there one line runs to each side. Each bit has
    to reach both ends of the stretch. Bumps are cells one level higher.
    least: level at the ends of the stretch."""
    def cell(x):
        return x0 + x, height + (x in bumps), row

    def fall(edge):
        return 15 - max(min(abs(t - edge) for t in ts) for ts in sources)

    low, high = min(map(min, sources)), max(map(max, sources))
    west = min((x for x in range(first, low) if x in spots and fall(x + 1) >= least), default=low)
    if fall(first) > 1:
        west = first - 1
    east = max((x for x in range(high + 1, last + 1) if x in spots and fall(x - 1) >= least), default=high)
    if fall(last) > 1:
        east = last + 1
    assert west < low and east > high
    for x in range(west + 1, east):
        g.dust(cell(x))
    ok = {cell(x) for x in spots}
    for xs, travel in ((range(west, first - 1, -1), "west"), (range(east, last + 1), "east")):
        if xs:
            line(g, [cell(x) for x in xs], travel, 0, (), ok, need=2)     # 2: write lines branch


def copy(g, x0, y0, z0, data_level, levels):
    """One copy of the registers with its address lines (which run north) and data and output
    lines (which run south). The caller feeds the first cell of each line.

    Only the upper copy decodes the write address. Its write lines are handed down to the lower
    copy in the gap, before their first repeater."""
    upper = y0 > 0
    rows = [(w, z0 + ROWS * (w - 1)) for w in WORDS]
    if upper:                                   # the torches below would power solid blocks here
        for x in {t for t, _, _ in READ.values()}:
            for _, z in rows:
                g.set((x0 + x, y0, z + READ_ROW), "glass")
    for b in BITS:
        x = x0 + column(TILE * b)
        line(g, [(x, y0 + 1, z) for z in range(z0, z0 + LENGTH)], "south", data_level,
             {(x, y0 + 1, z + WRITE_ROW) for _, z in rows}, need=3)
        line(g, [(x + 4, y0 + 1, z) for z in range(z0, rows[-1][1] + 1)], "south", 14,
             {(x + 4, y0 + 1, z + CUT) for _, z in rows}, need=2, end=OUT_LEVEL)
        for word, z in rows:
            cell(g, x, y0, z, b)

    def decode(table, word, z):
        """Torches of one word line. Returns their positions per address bit."""
        used = {c: (t, bit) for c, (t, bit, v) in table.items() if (word >> bit & 1) == v}
        for c, (t, _) in used.items():
            g.solid((x0 + c, y0 + 4, z))
            g.wall_torch((x0 + t, y0 + 4, z), "east" if t > c else "west")
        return [[t for t, k in used.values() if k == bit] for bit in range(3)]

    steps = {column(TILE * b + 1) for b in range(1, 8)}
    ends = {column(c) for c in range(48) if c % TILE == 5}
    for word, z in rows:
        word_line(g, y0 + 3, z + READ_ROW, x0, decode(READ, word, z + READ_ROW), 2, column(TILE * 7 + 2),
                  {column(c) for c in range(48) if c % TILE != 2}, ())
        z += WRITE_ROW
        if upper:
            word_line(g, y0 + 3, z, x0, decode(WRITE, word, z), 4, column(TILE * 7 + 4),
                      ends | {LINK + 3}, steps)
            x = x0 + LINK                       # twice inverted, two levels down each time
            g.wall_torch((x, y0 + 2, z + 1), "south")
            g.dust((x, y0 + 1, z + 1))
            g.wall_torch((x, y0, z), "north")
        else:
            word_line(g, y0 + 3, z, x0, [[LINK]], 4, column(TILE * 7 + 4), ends, steps | {LINK}, 2)
    for table, row in ((READ, READ_ROW), (WRITE, WRITE_ROW))[:1 + upper]:
        for c, (_, bit, v) in table.items():
            taps = {(x0 + c, y0 + 5, z + row) for word, z in rows if word >> bit & 1 == v}
            line(g, [(x0 + c, y0 + 5, z)
                     for z in range(z0 + START[c], min(t[2] for t in taps) - 1, -1)],
                 "north", levels.get((y0, c), 14), taps)


def cell(g, x, y, z, b):
    g.solid((x + 2, y + 2, z + READ_ROW))                               # gate block
    g.wall_torch((x + 2, y + 2, z + CUT), "north")
    g.dust((x + 3, y + 2, z + CUT))                                     # s
    g.solid((x + 3, y + 3, z + CUT))                                    # keeps s off the word lines
    g.dust((x + 2, y + 2, z + M_ROW))                                   # m
    g.solid((x + 2, y + 3, z + M_ROW))                                  # keeps m off the read line
    g.repeater((x + 2, y + 2, z + LATCH_ROW), "north", 2)
    g.repeater((x + 3, y + 2, z + LATCH_ROW), "west")
    g.solid((x + 4, y + 2, z + LATCH_ROW))
    g.dust((x + 4, y + 3, z + LATCH_ROW))
    g.solid((x + 2, y + 2, z + WRITE_ROW))                              # behind the latch
    g.dust((x + 1, y + 2, z + WRITE_ROW))                               # d
    g.solid((x + 1, y + 3, z + WRITE_ROW))
    if b:                                                               # the write line passes
        g.set((x, y + 2, z + WRITE_ROW), "glass")


def seal(g, x0, y0, z0):
    """Blocks over the first copy's address lines, where the second copy's lines run one step
    higher in the next column."""
    for c in READ:
        for z in range(z0, z0 + LENGTH):
            p = x0 + c, y0 + 6, z
            if p not in g.cells and (x0 + c, y0 + 5, z) in g.cells:
                g.solid(p)


def array(g, x0, z0, data_levels, address_levels):
    for y0, level in zip((0, LAYER), data_levels):
        copy(g, x0, y0, z0, level, address_levels)
    seal(g, x0, 0, z0)
