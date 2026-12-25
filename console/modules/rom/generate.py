"""Program ROM of the game computer: 128 words of 16 bits.

    python -m console.modules.rom.generate                        rom.schem with Pong
    python -m console.modules.rom.generate prog.asm -o x.schem    any program

Eight layers of 16 words, 4 blocks apart in height. Heights relative to a layer's base:

    y+1  bit lines along z, flowing south
    y+3  word lines along x, one per word at z = 9 + 2 * row, on unless the word is selected
    y+5  literal lines along z, x = 18..32, in the plane of the next layer's bit lines
    y+6  layer line along x at z = 7, on unless the layer is selected

A torch under a word line stores a 1: it lights the bit line while the word is selected. A
torch under a literal line lights the word line while the literal is 0. A layer line that is
on holds all literals of its layer at 0, so only the selected layer switches when the address
changes. The literals sit between bits 0..7 and 8..15, which keeps word lines short.

    z  0      address ports
    z  1..5   every address bit and its complement climb on glass; half way up a torch
              refreshes them, so the upper four layers get the opposite polarity
    z  6..8   gates that make the literals
    z  9..40  words
    z 41..46  bit lines join on spiral stairs down to the instruction ports
"""
import argparse
from pathlib import Path

from console import arch, isa
from rsc.assembler import AsmError, assemble
from rsc.blocks import Grid
from rsc.sim import Sim

ROOT = Path(__file__).resolve().parents[3]
LAYERS, ROWS, PITCH, BITS = 8, 16, 4, 16
ROW_BITS, LAYER_BITS = 4, 3
FIRST, LAST = 9, 39                    # z of the first and last word line
LITERAL_X, LAYER_X = 18, 36            # x of the first riser of the row and layer address bits
WEST, EAST = 2, 48                     # ends of the word lines
WEST_REPEATER, EAST_REPEATER = 17, 33
FACE = 46
ADDRESS, LAYER, WORD, BIT = ("light_blue_concrete", "purple_concrete", "white_concrete",
                             "orange_concrete")


def bit_x(b):
    return 2 + 2 * b if b < 8 else 34 + 2 * (b - 8)


def place(word):
    """(base height, z of the word line) of a ROM address."""
    layer, row = divmod(word, ROWS)
    return PITCH * layer, FIRST + 2 * row


def bit_torch(word, bit):
    """Cell of the torch that exists exactly if this bit of the word is 1."""
    y, z = place(word)
    return bit_x(bit), y + 2, z + 1


def riser(first_x, k, complement, layer):
    """x of the riser that carries address bit k (or its complement) at this layer."""
    upper = layer >= LAYERS // 2
    return first_x + 4 * k + 2 * (complement != upper)


def address_torch(word, k):
    """Torch that keeps the word line on while address bit k differs from the word's."""
    y, z = place(word)
    # The literal is the opposite of its riser and has to be 1 for the selected word.
    x = riser(LITERAL_X, k, bool(word >> k & 1), word // ROWS)
    side = "west" if x == LITERAL_X + 4 * ROW_BITS - 2 else "east"
    return (x + (1 if side == "east" else -1), y + 4, z), side


def climb(g, x, low, high, shift):
    """Dust zigzag on glass, z = 4 at heights with the parity of `shift`, else z = 5."""
    for y in range(low, high + 1):
        g.dust((x, y, 4 if (y - shift) % 2 == 0 else 5), "glass")


def add_risers(g, x, shift):
    """One address bit: true at x, complement at x + 2. shift is 1 for the layer bits, whose
    risers are one block higher because they feed the layer lines at y+6. The top bit has no
    complement: its riser changes polarity exactly where the bit's value in the layer number does."""
    top = x == LAYER_X + 4 * (LAYER_BITS - 1)
    g.repeater((x, 1, 0), "south", block=ADDRESS)
    for i in range(1 if top else 3):
        g.dust((x + i, 1, 1), ADDRESS)
    for y, z in ((2, 2), (3, 1), (4, 2)):
        g.dust((x, y, z), "glass")
    g.repeater((x, 4, 3), "south", block=ADDRESS)
    if shift:
        g.solid((x, 4, 4), ADDRESS)
    c = x + 2
    if not top:
        g.dust((c, 2, 2), "glass")
        if shift:
            g.dust((c, 2, 3), ADDRESS)
        g.solid((c, 2, 3 + shift), ADDRESS)
        g.torch((c, 3, 3 + shift))
        g.solid((c, 4, 3 + shift), ADDRESS)
    for r in (x,) if top else (x, c):
        climb(g, r, 4 + shift, 18 + shift, shift)
        # Inverting refresh: the riser's end points into a block with a torch on top.
        g.solid((r, 18 + shift, 3), ADDRESS)
        g.torch((r, 19 + shift, 3))
        g.solid((r, 20 + shift, 3), ADDRESS)
        climb(g, r, 20 + shift, 33 + shift, shift)


def add_layer(g, layer):
    y = PITCH * layer
    # Layer line: OR of the address bits that differ from this layer's number.
    last = LAYER_X + 4 * (LAYER_BITS - 1)
    for x in range(LITERAL_X, last + 1):
        if x == EAST_REPEATER:
            g.repeater((x, y + 6, 7), "west", block=LAYER)
        else:
            g.dust((x, y + 6, 7), LAYER)
    for k in range(LAYER_BITS):
        x = riser(LAYER_X, k, bool(layer >> k & 1), layer)
        g.repeater((x, y + 6, 6), "south", block=ADDRESS)
    # Literals: NOR of a riser and the layer line, whose support is the gate's block.
    for x in range(LITERAL_X, LITERAL_X + 4 * ROW_BITS, 2):
        g.dust((x, y + 5, 6), ADDRESS)
        g.solid((x, y + 6, 6), ADDRESS)    # keeps the layer line off this dust
        g.wall_torch((x, y + 5, 8), "south")
        for z in range(FIRST, LAST + 1):
            if z == 24:
                g.repeater((x, y + 5, z), "south", block=ADDRESS)
            else:
                g.dust((x, y + 5, z), ADDRESS)
    for b in range(BITS):
        x = bit_x(b)
        for z in range(FIRST + 1, LAST + 2):
            if z == 25:
                g.repeater((x, y + 1, z), "south", block=BIT)
            else:
                g.dust((x, y + 1, z), BIT)
        g.repeater((x, y + 1, 41), "south", block=BIT)


def add_word(g, word, value):
    y, z = place(word)
    for x in range(WEST, EAST + 1):
        if x in (WEST_REPEATER, EAST_REPEATER):
            g.repeater((x, y + 3, z), "west" if x == WEST_REPEATER else "east", block=WORD)
        else:
            g.dust((x, y + 3, z), WORD)
    for k in range(ROW_BITS):
        g.wall_torch(*address_torch(word, k))
    for b in range(BITS):
        if value >> b & 1:
            g.wall_torch(bit_torch(word, b), "south")


def spiral(g, x, z, refresh):
    """Stairs down from the top bit line to y = 1 on 2 x 2 blocks, one turn per layer. At the
    heights in `refresh` a repeater drives a block, and the dust below that block goes on."""
    top = PITCH * (LAYERS - 1) + 1
    corners = [(x, z), (x, z + 1), (x + 1, z + 1), (x + 1, z)]
    for y in range(top, 0, -1):
        cx, cz = corners[(top - y) % 4]
        if y + 1 not in refresh:
            g.dust((cx, y, cz), BIT)
        if y in refresh:
            g.repeater((x + 1, y, z), "north", block="glass")
            g.solid((x + 1, y, z - 1), BIT)
            g.dust((x + 1, y - 1, z - 1), BIT)
            g.dust((x + 1, y - 2, z), BIT)


def add_stairs(g, b):
    """Joins the eight lines of a bit. Neighbouring bits use rows two blocks apart in z."""
    x, far = bit_x(b), b % 2
    turns = [PITCH * n + 2 for n in range(LAYERS - 1)]    # where a spiral passes z = 42 or 44
    if far:
        for n in range(LAYERS):
            y = PITCH * n + 1
            if y == 13:     # the neighbour's refresh has dust right next to this cell
                g.repeater((x, y, 42), "south", block=BIT)
            else:
                g.dust((x, y, 42), BIT)
            g.dust((x, y, 43), BIT)
        for y in turns:     # keeps the neighbour's spiral off this line
            if y != 14:
                g.solid((x, y, 42), BIT)
        spiral(g, x, 44, (23, 11))
        g.dust((x, 1, 45), BIT)
    else:
        spiral(g, x, 42, (15,))
        g.repeater((x, 1, 43), "south", block=BIT)
        g.dust((x, 1, 44), BIT)
        g.dust((x, 1, 45), BIT)
        g.solid((x, 2, 44), BIT)
    g.repeater((x, 1, FACE), "south", block=BIT)


def build(words=()):
    """Returns (grid, inputs, outputs), ports as {name: (cell, travel)}. Missing words are 0."""
    words = list(words)
    if len(words) > isa.ROM_WORDS:
        raise ValueError(f"program has {len(words)} words, ROM holds {isa.ROM_WORDS}")
    if any(not 0 <= w <= 0xFFFF for w in words):
        raise ValueError("every word must be 0..65535")
    words += [0] * (isa.ROM_WORDS - len(words))
    g = Grid()
    inputs = {}
    for k in range(ROW_BITS + LAYER_BITS):
        shift = k >= ROW_BITS
        x = LAYER_X + 4 * (k - ROW_BITS) if shift else LITERAL_X + 4 * k
        add_risers(g, x, int(shift))
        inputs[f"A{k}"] = ((x, 1, 0), "south")
    for n in range(LAYERS):
        add_layer(g, n)
    for i, w in enumerate(words):
        add_word(g, i, w)
    for b in range(BITS):
        add_stairs(g, b)
    for x in (WEST - 1, EAST + 2):      # the outer rows of the box are inert
        g.solid((x, 0, FACE))
    return g, inputs, {f"I{b}": ((bit_x(b), 1, FACE), "south") for b in range(BITS)}


def read_back(cells):
    """The 128 words stored in a grid's cells, from the torches alone."""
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
    ap.add_argument("source", nargs="?", default=ROOT / "console" / "programs" / "pong.asm")
    ap.add_argument("-o", "--output", default=Path(__file__).with_name("rom.schem"))
    a = ap.parse_args()
    out = Path(a.output)
    if out.suffix != ".schem":
        ap.error("the output file must end in .schem")
    try:
        words = assemble(Path(a.source).read_text(), isa)
    except (AsmError, OSError) as e:
        ap.exit(1, f"{e}\n")
    grid = write_schem(words, out)
    lo, hi = grid.bounds()
    print(f"{out}: {len(words)} words, size {[h - l + 1 for l, h in zip(lo, hi)]}, "
          f"minimum corner {lo}, {len(grid.cells)} blocks")


if __name__ == "__main__":
    main()
