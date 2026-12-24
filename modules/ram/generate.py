"""32-byte RAM. Run: python -m modules.ram.generate

Four storage layers of 8 words x 8 bits are stacked above a wiring space. The storage cell is
the one from modules/memory_cell. Seen from above:

    x 2..29   address decoder    x 30..92  storage     z 0..38
    x 2..27   literal towers     x 30..92  data towers and output shafts   z 39..44
    everything below y=8 and z 43..54: wiring between the ports and the towers

Decoder: every literal (A0, NOT A0, ..., MRE, MWE, P2) is a dust line along z above the word
lanes. A torch hanging off it switches a lane on while the literal is 0, so a lane carries
NOT(all literals are 1) and one more torch turns it into the word line. P2 is an ordinary
literal, so a word opens only while P2, MWE and the whole address agree.

Signals climb on glass staircases and descend on stone ones. Each data path has one repeater
halfway up, which is why layers 2 and 3 are tapped from a second staircase further south.
"""
from pathlib import Path

from rsc.arch import RAM
from rsc.blocks import Grid, run_wire
from rsc.sim import Sim

BIT, PAIR, WORDS, BITS = 8, 10, 8, 8
X0 = 30                    # first storage column
BASE = (7, 13, 20, 26)     # floor of each layer; the odd step changes the staircase's side
LAST = 38                  # last storage row
TOWER = 41                 # row where a signal enters its staircase
LANES = [(w, PAIR * (w // 2) + (8 if w % 2 else 0), PAIR * (w // 2) + (5 if w % 2 else 3))
         for w in range(WORDS)]   # word, z of its write lane, z of its read lane


def lay_path(g, cells, level=None, sources=(), keep=(), block="stone"):
    """run_wire for a path with corners and stairs. Returns {cell: level}.

    A repeater only fits where the path is straight and flat on both sides.
    """
    dirs = {(1, 0, 0): "east", (-1, 0, 0): "west", (0, 0, 1): "south", (0, 0, -1): "north"}
    step = [tuple(b - a for a, b in zip(p, q)) for p, q in zip(cells, cells[1:])]
    keep, joins = set(keep) | set(sources), set(sources)
    fits = {i for i in range(1, len(cells) - 1)
            if step[i - 1] == step[i] and step[i] in dirs and cells[i] not in keep}
    repeaters = set()
    while True:
        now, levels = level, {}
        for i, c in enumerate(cells):
            if i in repeaters:
                now = 16
            elif i or level is None:
                now = now and now - 1
            if c in joins:
                now = 15 if now is None else min(now, 15)
            levels[c] = min(now, 15)
            if now < 1:
                spot = max((k for k in fits if max(repeaters, default=0) < k <= i), default=None)
                if spot is None:
                    raise ValueError(f"no room for a repeater before {c}")
                repeaters.add(spot)
                break
        else:
            break
    for i, c in enumerate(cells):
        if i in repeaters:
            g.repeater(c, dirs[step[i]], block=block)
        else:
            g.dust(c, block)
    return levels


def track(*corners):
    """All cells along axis-parallel legs; y changes one per cell along the way."""
    cells = [corners[0]]
    for end in corners[1:]:
        while cells[-1] != end:
            x, y, z = cells[-1]
            sign = lambda a, b: (b > a) - (b < a)
            cells.append((x + sign(x, end[0]), y + sign(y, end[1]), z + sign(z, end[2])))
    return cells


def tower(g, x, y0, heights):
    """Staircase from (x, y0, TOWER), which must be driven to 15, and a repeater north per tap.

    heights: tap height in layers 0..3, None where the layer does not need the signal.
    Returns {layer: first cell of the tapped line}.
    """
    turn, starts = heights["turn"], {}
    top = max(h for k, h in heights.items() if k != "turn" and h is not None)
    for y in range(y0, min(turn, top) + 1):
        g.dust((x, y, TOWER - (y + 1) % 2), "glass")
    if top > turn:
        g.repeater((x, turn, TOWER + 1), "south")
        for y in range(turn, top + 1):
            g.dust((x, y, TOWER + 2 + (y + 1) % 2), "glass")
    for layer, h in heights.items():
        if layer != "turn" and h is not None:
            z = TOWER - 2 if h < turn else TOWER + 1
            g.repeater((x, h, z), "north")
            starts[layer] = (x, h, z - 1)
    return starts


def storage(g, base):
    """One layer of 8 x 8 cells without its data lines (see modules/memory_cell)."""
    for w in range(WORDS):
        z = PAIR * (w // 2)
        data, latch, gate, travel = (0, 1, 2, "south") if w % 2 == 0 else (8, 7, 6, "north")
        for b in range(BITS):
            x, y = X0 + BIT * b, base + 1
            g.dust((x + 1, y, z + data))
            g.dust((x + 2, y, z + data))
            g.repeater((x + 2, y, z + latch), travel)
            g.repeater((x + 3, y, z + latch), "west")
            g.dust((x + 4, y, z + latch))
            g.comparator((x + 2, y, z + gate), travel)
            g.dust((x + 3, y, z + gate))
    for b in range(BITS):
        x, y = X0 + BIT * b, base + 1
        rows = range(4, LAST, PAIR)
        for z in rows:
            for dz in (-1, 0, 1):
                g.dust((x + 2, y, z + dz))
            g.repeater((x + 3, y, z), "east")
            g.dust((x + 4, y, z))
            g.dust((x + 5, y, z))
        run_wire(g, [(x + 6, y, z) for z in range(rows[0], LAST + 1)], "south", None,
                 sources={(x + 6, y, z): 13 for z in rows})
        g.repeater((x + 6, y, LAST + 1), "south")


def literal_column(name, bit=1):
    order = [(f"A{i}", v) for i in range(5) for v in (1, 0)] + [("MRE", 1), ("MWE", 1), ("P2", 1)]
    return 2 + 2 * order.index((name, bit))


def word_literals(layer, word, strobes):
    address = 8 * layer + word
    return [(f"A{i}", address >> i & 1) for i in range(5)] + [(s, 1) for s in strobes]


def decoder(g, literal_starts):
    taps = {}
    for layer, base in enumerate(BASE):
        y = base + 3
        for w, z_write, z_read in LANES:
            down = w % 2 == 0
            z = PAIR * (w // 2)
            for lane, strobes, row, hang, dx in (
                    (z_write, ("MWE", "P2"), z + (1 if down else 7), "south" if down else "north", 4),
                    (z_read, ("MRE",), z + (2 if down else 6), "north" if down else "south", 3)):
                torches = []
                for lit in word_literals(layer, w, strobes):
                    x = literal_column(*lit)
                    taps.setdefault((lit, layer), []).append((x, y + 2, lane))
                    g.wall_torch((x + 1, y + 1, lane), "east")
                    torches.append((x + 1, y, lane))
                run_wire(g, [(x, y, lane) for x in range(torches[0][0], X0 - 2)], "east", None,
                         sources=torches)
                g.solid((X0 - 2, y, lane))
                g.wall_torch((X0 - 1, y, lane), "east")
                ends = [X0 + BIT * b + dx for b in range(BITS)]
                run_wire(g, [(x, y, lane) for x in range(X0, ends[-1] + 1)], "east", 15,
                         keep_dust=[(x, y, lane) for x in ends])
                for x in ends:
                    g.wall_torch((x, y - 1, row), hang)
    for key, cells in taps.items():
        x, y, z0 = literal_starts[key]
        run_wire(g, [(x, y, z) for z in range(z0, min(c[2] for c in cells) - 1, -1)], "north", 15,
                 keep_dust=cells)


def literal_inputs(g):
    """Port to literal lines. Returns {(literal, layer): first cell of the line}."""
    lanes = {"A0": 43, "A1": 45, "A2": 47, "A3": 49, "A4": 51, "MRE": 51, "MWE": 49, "P2": 47}
    starts = {}
    for name, lane in lanes.items():
        port, _ = RAM.cell(RAM.port(name))
        x = literal_column(name)
        first = (port[0], 5, port[2] - 1)
        main = track(first, (port[0], 5, lane), (x, 5, lane))
        if name[0] == "A":
            # The complement: the same wire two columns on, ending in a torch.
            t = track((x, 5, lane), (x + 2, 5, lane), (x + 2, 5, TOWER + 2))
            assert t[-1] == (x + 2, 5, TOWER + 2)
            levels = lay_path(g, main + t[1:-1], 15, keep=[main[-1]])
            g.solid(t[-1])
            g.wall_torch((x + 2, 5, TOWER + 1), "north")
            lay_path(g, track(main[-1], (x, 5, TOWER + 2)), levels[main[-1]])
        else:
            lay_path(g, main + track(main[-1], (x, 5, TOWER + 2))[1:], 15)
        g.repeater((x, 5, TOWER + 1), "north")
        for bit in (1, 0) if name[0] == "A" else (1,):
            heights = {"turn": BASE[1] + 6}
            for layer, base in enumerate(BASE):
                unused = name in ("A3", "A4") and layer >> (name == "A4") & 1 != bit
                heights[layer] = None if unused else base + 5
            for layer, cell in tower(g, literal_column(name, bit), 5, heights).items():
                starts[(name, bit), layer] = cell
    return starts


def data_inputs(g):
    """Port to data lines. Low bits cross at y=3, high bits below them at y=1."""
    for b in range(BITS):
        (px, _, pz), _ = RAM.cell(RAM.port(f"W{b}"))
        x, y = X0 + BIT * b, 3 if b < 4 else 1
        lane = 43 + 2 * b if b < 4 else 36 + 2 * b
        down = track((px, 5, pz - 1), (px, y, pz - 6 + y))
        lay_path(g, down + track(down[-1], (px, y, lane), (x, y, lane), (x, y, TOWER + 2))[1:], 15)
        g.repeater((x, y, TOWER + 1), "north")
        heights = {"turn": BASE[1] + 2, **{k: base + 1 for k, base in enumerate(BASE)}}
        for _, y1, z0 in tower(g, x, y, heights).values():
            run_wire(g, [(x, y1, z) for z in range(z0, -1, -1)], "north", 15,
                     keep_dust=[(x, y1, z) for z in (0, 8, 10, 18, 20, 28, 30, 38)], reserve=3)


RING = [(0, 1), (0, 2), (-1, 2), (-2, 2), (-3, 2), (-3, 1), (-3, 0), (-2, 0), (-1, 0), (0, 0)]
FLAT = {6: (0, 1, 3, 4), 7: (0, 3, 4)}   # steps of one turn that stay level


def data_outputs(g):
    """Shaft that collects one bit from all layers, then a wire to its port."""
    for b in range(BITS):
        (px, _, pz), _ = RAM.cell(RAM.port(f"D{b}"))
        x, z = X0 + BIT * b + 6, LAST + 2
        cells = [(x, BASE[3] + 1, z)]
        for upper, lower in zip(BASE[:0:-1], BASE[-2::-1]):
            y = upper + 1
            for i, (dx, dz) in enumerate(RING):
                y -= i not in FLAT[upper - lower]
                cells.append((x + dx, y, z + dz))
        joins = [(x, base + 1, z) for base in BASE]
        y, lane = (7, 43 + 2 * b) if b < 4 else (5, 39 + 2 * b)
        cells += track(cells[-1], (x, y, z + 9 - y - 1))[1:]
        cells += track(cells[-1], (x, y, lane), (px, y, lane), (px, y, pz - 1 - (y - 5)), (px, 5, pz - 1))[1:]
        lay_path(g, cells, sources=joins)


def ports():
    cells = {p.name: (RAM.cell(p), p.dir) for p in RAM.ports}
    return ({n: c for n, (c, d) in cells.items() if d == "in"},
            {n: c for n, (c, d) in cells.items() if d == "out"})


def build():
    g = Grid()
    for base in BASE:
        storage(g, base)
    decoder(g, literal_inputs(g))
    data_inputs(g)
    data_outputs(g)
    inputs, outputs = ports()
    for cell, travel in [*inputs.values(), *outputs.values()]:
        g.repeater(cell, travel)
    return g, inputs, outputs


if __name__ == "__main__":
    grid, _, _ = build()
    with Sim(grid) as sim:
        grid = sim.settled_grid()
    path = Path(__file__).with_name("ram.schem")
    grid.save(path)
    print(path, "size", [h - l + 1 for l, h in zip(*grid.bounds())], "blocks", len(grid.cells))
