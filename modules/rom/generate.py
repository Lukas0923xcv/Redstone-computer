"""Program ROM: 64 words of 16 bits.

    python -m modules.rom.generate                              rom.schem with Fibonacci
    python -m modules.rom.generate programs/multiply.asm -o multiply_rom.schem

Four layers of 16 words, 6 blocks apart in height. Each layer is an AND-OR array of dust and
hanging torches. Heights are relative to the layer:

    y+5  address lines along z: A0..A5 at x = 2..12, their complements at x = 24..14
    y+3  word lines along x, one per word at z = 8 + 2 * row
    y+1  bit lines along z, bit b at x = 14 + 2 * b, straight above its output port

A word line is on unless its address is selected. Under every word line hangs one torch per
stored 1, which lights the bit line below while the word is selected. Only these torches
depend on the program; bit_torch() says where each one is.

    z  0..7   address lines are inverted and turned back south
    z  8..39  words
    z 40..54  risers carry the address up (x <= 12), slides bring the bits down (x >= 14)
    z 55      ports
"""
import argparse
from pathlib import Path

from rsc import arch, isa
from rsc.assembler import AsmError, assemble
from rsc.blocks import Grid
from rsc.sim import Sim

ROOT = Path(__file__).resolve().parent.parent.parent
LAYERS, ROWS, PITCH = 4, 16, 6
ABITS, BITS = 6, 16
FIRST, LAST = 8, 38                   # z of the first and last word line of a layer
WORD_REPEATERS = (13, 27, 41)         # x; odd, because bit torches need the even cells
ADDRESS, INVERTED, WORD, BIT = ("light_blue_concrete", "blue_concrete", "white_concrete",
                                "orange_concrete")


def true_x(k):
    return 2 + 2 * k


def complement_x(k):
    return 24 - 2 * k


def place(word):
    """(base height, z of the word line) of a ROM address."""
    layer, row = divmod(word, ROWS)
    return PITCH * layer, FIRST + 2 * row


def bit_torch(word, bit):
    """Cell of the torch that exists exactly if this bit of the word is 1."""
    y, z = place(word)
    return 14 + 2 * bit, y + 2, z + 1


def route(g, cells, block, level=15, keep=(), glass=()):
    """Dust along a path that may climb, with repeaters where the signal would die.

    level  strength at the first cell
    keep   cells that must stay dust because something taps them
    glass  cells whose support must not cut the dust below it
    Returns the strength at the last cell.
    """
    def flat(i):
        if not 0 < i < len(cells) - 1:
            return None
        before, after = ([b - a for a, b in zip(cells[j], cells[j + 1])] for j in (i - 1, i))
        if before != after or before[1]:
            return None
        return {(1, 0): "east", (-1, 0): "west", (0, 1): "south", (0, -1): "north"}[
            before[0], before[2]]

    repeaters, start = set(), 0
    while start + level < len(cells):
        spot = next((i for i in range(start + level, start, -1)
                     if flat(i) and cells[i] not in keep), None)
        if spot is None:
            raise ValueError(f"no room for a repeater after {cells[start]}")
        repeaters.add(spot)
        start, level = spot + 1, 15
    for i, c in enumerate(cells):
        support = "glass" if c in glass else block
        if i in repeaters:
            g.repeater(c, flat(i), block=support)
        else:
            g.dust(c, support)
    return level - (len(cells) - 1 - start)


def add_risers(g, k):
    """Address bit k from its port up to all four layers. Returns {base height: strength}."""
    x, z_port = true_x(k), arch.ROM.size[2] - 1
    g.repeater((x, 5, z_port), "north")
    g.dust((x, 5, z_port - 1), ADDRESS)
    levels = {}
    # Two branches: along y=4 for the lower two layers, up a stair for the upper two.
    low = [(x, 4, z) for z in range(53, 42, -1)]
    high = [(x, 59 - z, z) for z in range(53, 42, -1)]
    for branch, first_layer in ((low, 0), (high, 2)):
        route(g, branch, ADDRESS, 14, glass=[(x, 6, 53)])  # both branches start at z = 53
        bottom = branch[-1][1]
        g.repeater((x, bottom, 42), "north", block=ADDRESS)
        # Dust on glass zigzags straight up; it only conducts upwards.
        for i in range(PITCH + 2):
            g.dust((x, bottom + i, 41 - i % 2), "glass")
        for layer in (first_layer, first_layer + 1):
            y = PITCH * layer
            levels[y] = 15 - (y + 5 - bottom)
    return levels


def add_address_lines(g, k, y, level):
    """Address bit k and its complement on the layer with base height y."""
    x, back, top = true_x(k), complement_x(k), y + 5
    taps = {(c, top, FIRST + 2 * r) for r in range(ROWS) for c in (x, back)}
    south = [(back, top, z) for z in range(FIRST, LAST + 1)]
    if k % 2:  # inverter in line, row on the height of the address lines
        turn = 7 - (5 - k)
        end = turn + 1
        g.solid((x, top, turn), INVERTED)
        g.wall_torch((x + 1, top, turn), "east")
        row = [(c, top, turn) for c in range(x + 2, back + 1)]
        row += [(back, top, z) for z in range(turn + 1, FIRST)]
    else:      # inverter hangs down, row two lower, so that rows fit next to each other
        turn = 6 - (4 - k)
        end = turn + 1
        g.wall_torch((x, top - 1, turn), "north")
        row = [(c, top - 2, turn) for c in range(x, back + 1)]
        row += [(back, top - 1, turn + 1)]
        row += [(back, top, z) for z in range(turn + 2, FIRST)]
    true = [(x, top, z) for z in range(39, end - 1, -1)]
    route(g, true, ADDRESS, level - 1, keep=taps | {true[-1]})
    route(g, row + south, INVERTED, 15, keep=taps | {row[0]})


def add_word(g, word, value):
    y, z = place(word)
    for x in range(1, 45):
        if x in WORD_REPEATERS:
            g.repeater((x, y + 3, z), "east", block=WORD)
        else:
            g.dust((x, y + 3, z), WORD)
    for k in range(ABITS):
        if word >> k & 1:   # on while the address bit is 0
            g.wall_torch((true_x(k) - 1, y + 4, z), "west")
        else:               # on while the address bit is 1
            g.wall_torch((complement_x(k) + 1, y + 4, z), "east")
    for b in range(BITS):
        if value >> b & 1:
            g.wall_torch(bit_torch(word, b), "south")


def add_bit_lines(g, b):
    x, z_port = 14 + 2 * b, arch.ROM.size[2] - 1
    # Top layer: down a slide with one block per step, y + z = 59, to the port.
    top = PITCH * (LAYERS - 1) + 1
    taps = [(x, PITCH * n + 1, FIRST + 1 + 2 * r) for n in range(LAYERS) for r in range(ROWS)]
    line = lambda y, last: [(x, y, z) for z in range(FIRST + 1, last + 1)]
    route(g, line(top, 39), BIT, keep=taps)
    g.repeater((x, top, 40), "south", block=BIT)
    g.solid((x, top, 41), BIT)
    for z in range(41, z_port):
        g.dust((x, 59 - z, z), BIT)
    g.repeater((x, arch.NORTH_PORT_Y, z_port), "south", block=BIT)
    # Lower layers join through a repeater into the block that carries the slide.
    for n in (2, 1):
        y = PITCH * n + 1
        z = 58 - y  # here the slide is at y + 1, so its support is at y
        route(g, line(y, z - 2), BIT, keep=taps)
        g.repeater((x, y, z - 1), "south", block=BIT)
    route(g, line(1, 49) + [(x, 2, 50), (x, 3, 51), (x, 4, 52)], BIT, keep=taps)
    g.repeater((x, 4, 53), "south", block=BIT)


def build(words=()):
    """Returns (grid, input ports, output ports). Missing words are 0."""
    words = list(words)
    if len(words) > isa.ROM_WORDS:
        raise ValueError(f"program has {len(words)} words, ROM holds {isa.ROM_WORDS}")
    if any(not 0 <= w <= 0xFFFF for w in words):
        raise ValueError("every word must be 0..65535")
    words += [0] * (isa.ROM_WORDS - len(words))
    g = Grid()
    for k in range(ABITS):
        for y, level in add_risers(g, k).items():
            add_address_lines(g, k, y, level)
    for i, w in enumerate(words):
        add_word(g, i, w)
    for b in range(BITS):
        add_bit_lines(g, b)
    ports = lambda d: {p.name: arch.ROM.cell(p) for p in arch.ROM.ports if p.dir == d}
    return g, ports("in"), ports("out")


def read_back(cells):
    """The 64 words stored in a grid's cells, from the torches alone."""
    return [sum(1 << b for b in range(BITS) if bit_torch(n, b) in cells)
            for n in range(isa.ROM_WORDS)]


def write_schem(words, path):
    """Save the ROM at rest with address 0 applied, which is what RESET gives."""
    with Sim(build(words)[0]) as sim:
        grid = sim.settled_grid()
    grid.save(path)
    return grid


def main():
    ap = argparse.ArgumentParser(description="Turn a program into a ROM schematic.")
    ap.add_argument("source", nargs="?", default=ROOT / "programs" / "fibonacci.asm")
    ap.add_argument("-o", "--output", default=Path(__file__).with_name("rom.schem"))
    a = ap.parse_args()
    out = Path(a.output)
    if out.suffix != ".schem":
        ap.error("the output file must end in .schem")
    try:
        words = assemble(Path(a.source).read_text())
    except (AsmError, OSError) as e:
        ap.exit(1, f"{e}\n")
    grid = write_schem(words, out)
    lo, hi = grid.bounds()
    print(f"{out}: {len(words)} words, size {[h - l + 1 for l, h in zip(lo, hi)]}, "
          f"minimum corner {lo}, {len(grid.cells)} blocks")


if __name__ == "__main__":
    main()
