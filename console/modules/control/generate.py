"""Instruction decoder, immediate and player keys. Run: python -m console.modules.control.generate

decoder.py   opcode to control signals and D = immediate, the eastern two thirds
keys.py      one latch lane per key and the chain that finds the lowest pending key
this file    ports, the gates D = pending keys for IN, and the wires between the two halves
"""
from pathlib import Path

from rsc.blocks import Grid, run_wire
from rsc.sim import Sim

from . import decoder, keys
from .wires import Router

IN_ROW = 6                        # NOT IN runs west here at y = 3
KEY_GATE = {b: decoder.IMMEDIATE[b] + 3 for b in range(4)}    # column of IN AND Q<b>
WIRE = "magenta_concrete"
SOUTH = decoder.SOUTH
WIRE_ORDER = (1, 2, 4, 3, 0)      # 23 of the 120 orders find room for all five, this is the shortest


def key_ports():
    inputs = {f"KEY{k}": ((0, 1, z), "east") for k, z in enumerate(keys.ROWS)}
    inputs |= {"P2": ((0, 1, keys.ROWS[-1] + 2), "east"), "RST": ((16, 1, SOUTH), "north")}
    outputs = {"KP": ((20, 1, SOUTH), "south"), "KI0": ((26, 1, SOUTH), "south"),
               "KI1": ((30, 1, SOUTH), "south")}
    return inputs, outputs


def in_gates(g):
    """D<b> = IN AND Q<b>, joining the immediate next to the port. Returns {b: pin for Q<b>}."""
    pins = {}
    z = IN_ROW
    xs = KEY_GATE.values()
    g.dust((max(xs), 3, z), WIRE)             # joins the product line of IN
    g.repeater((max(xs) - 1, 3, z), "west", block=WIRE)
    for x in range(max(xs) - 2, min(xs) - 1, -1):
        g.dust((x, 3, z), WIRE)
    for b, x in KEY_GATE.items():
        g.wall_torch((x, 2, z - 1), "north")
        g.dust((x, 1, z - 1), WIRE)
        g.comparator((x, 1, z - 2), "north", block=WIRE)
        g.solid((x, 1, z - 3), WIRE)
        g.repeater((x, 1, z - 4), "north", block=WIRE)
        g.solid((x, 1, z - 5), WIRE)
        # side input: NOT Q
        g.repeater((x - 1, 1, z - 2), "east", block=WIRE)
        g.solid((x - 2, 1, z - 2), WIRE)
        west = x == min(xs)
        turn = z if west else z + 1
        for k in range(z - 1, turn + 1):
            g.dust((x - 2, 1, k), WIRE)
        # that inverter hangs under the end of the wire from Q; at the west end it is turned,
        # which leaves room for RST
        pins[b] = (x - 3, 3, turn) if west else (x - 2, 3, turn + 1)
        g.dust(pins[b], WIRE)
        g.wall_torch((x - 2, 2, turn), "east" if west else "north")
    return pins


def strobes(g):
    """Lines the lanes listen to: IN (also on RST), JK, and the window after P2 (or on RST).
    Returns the pin that still wants RST."""
    x, z = keys.IN_LINE, IN_ROW
    g.dust((x, 3, z + 1), WIRE)
    g.comparator((x, 3, z + 2), "south", block=WIRE)
    g.repeater((x - 1, 3, z + 2), "east", block=WIRE)
    g.dust((x - 2, 3, z + 2), WIRE)
    g.repeater((x, 3, z + 3), "south", block=WIRE)

    jk, z = decoder.COLUMN["JK"], keys.ROWS[0] - 2
    g.wall_torch((jk - 1, 2, z), "west")
    for k in range(jk - 1, keys.CHAIN, -1):
        g.dust((k, 1, z), WIRE)
    g.dust((keys.CHAIN, 2, z), WIRE)

    # P2 AND NOT (P2 two rt ago): 2 rt wide whatever the width of P2
    z = keys.ROWS[-1] + 2
    for c in ((1, 1, z), (2, 2, z), (3, 3, z), (4, 3, z), (5, 3, z), (4, 3, z - 1)):
        g.dust(c, WIRE)
    g.comparator((6, 3, z), "east", block=WIRE)
    g.repeater((5, 3, z - 1), "east", 2, block=WIRE)
    g.dust((6, 3, z - 1), WIRE)
    g.dust((7, 3, z), WIRE)
    g.repeater((8, 3, z), "east", block=WIRE)
    for c in ((9, 3, z), (9, 3, z - 1), (10, 3, z - 1)):
        g.dust(c, WIRE)
    # RST joins the window line from the east
    for x in (14, 15, 16):
        g.dust((x, 1, z), WIRE)
    g.solid((15, 2, z), WIRE)                 # keeps RST off the climb of Q3
    g.repeater((13, 1, z), "west", block=WIRE)
    g.dust((12, 1, z), WIRE)
    g.dust((12, 2, z - 1), "glass")
    g.dust((12, 3, z), "glass")
    g.solid((12, 2, z - 2), WIRE)
    return (keys.IN_LINE - 2, 3, IN_ROW + 2)


def key_number(g):
    """KP = NOT T4, KI0 = L1 or L3, KI1 = L2 or L3 with L<k> = T<k> AND NOT T<k+1>."""
    x = keys.CHAIN + 1
    for m in keys.ROWS[1:]:
        g.comparator((x, 1, m - 1), "east", block=WIRE)
        g.repeater((x, 1, m), "north", block=WIRE)
        g.dust((x, 1, m + 1), WIRE)
        g.dust((x + 1, 1, m - 1), WIRE)
    one, two, three = (m - 1 for m in keys.ROWS[1:])

    def wire(*cells):
        for c in cells:
            g.dust(c, WIRE)

    # L1: east under the decoder, then south to KI0
    run_wire(g, [(k, 1, one) for k in range(x + 1, 26)], "east", 9, final=14, block=WIRE)
    run_wire(g, [(26, 1, k) for k in range(one, SOUTH)], "south", 12, block=WIRE,
             keep_dust=[(26, 1, three)])
    # L3: over the lines of SET and CLR, one repeater towards each output
    wire((21, 2, three), (22, 3, three), (24, 3, three), (25, 2, three))
    g.repeater((23, 3, three), "east", block=WIRE)
    g.repeater((22, 3, three + 1), "south", block=WIRE)
    z = three + 2
    wire(*((k, 3, z) for k in range(22, 29)), (29, 2, z), (30, 1, z), (30, 1, z + 1))
    # L2: over the same lines further north, then down into KI1
    z = two + 1
    wire((20, 1, z), (21, 2, z), (22, 3, z))
    run_wire(g, [(k, 3, z) for k in range(23, 28)], "east", 4, block=WIRE)
    wire(*((28, 3, k) for k in range(z, three + 2)))
    # KP
    z = three + 2
    g.dust((x + 1, 1, z), WIRE)
    g.solid((x + 1, 2, z), WIRE)
    g.solid((x + 2, 1, z), WIRE)
    g.torch((x + 2, 2, z))
    g.dust((x + 2, 2, z + 1), WIRE)
    g.solid((x + 3, 2, z + 1), WIRE)          # keeps it off the line of SET
    g.dust((x + 1, 2, z + 1), WIRE)           # the port reads the block under this one


def long_wires(g, q_pins, rst_pin):
    box = ((1, decoder.COLUMN["IN"] + 4), (1, 5), (1, SOUTH - 1))
    routes = wire_ends(q_pins, rst_pin)
    for i in WIRE_ORDER:
        levels, pin = routes[i]
        router = Router(g, box)
        path = router.path(list(levels), pin)
        router.lay(path, levels[path[0]])


def wire_ends(q, rst):
    """[(level of each cell the wire may start from, pin)], RST first, then the keys."""
    out = [({(16, 1, SOUTH - 1): 15, (15, 1, SOUTH - 1): 14, (14, 1, SOUTH - 1): 13}, rst)]
    for k, m in enumerate(keys.ROWS):
        level = {(14, 5, m): 6, (13, 5, m): 5, (7, 5, m - 1): 10, (7, 5, m - 2): 9, (6, 5, m - 2): 8}
        level |= {(x, 5, m): 4 + x for x in range(7, 12)}
        out.append((level, q[k]))
    return out


def build():
    """(grid, inputs, outputs), ports as {name: (cell, travel direction)}."""
    g = Grid()
    inputs, outputs = decoder.ports()
    for mine, theirs in zip((inputs, outputs), key_ports()):
        mine.update(theirs)
    for cell, travel in (*inputs.values(), *outputs.values()):
        g.repeater(cell, travel)
    decoder.decoder(g)
    keys.lanes(g)
    q_pins = in_gates(g)
    rst_pin = strobes(g)
    key_number(g)
    g.solid((max(decoder.PRODUCTS) + 1, 0, 0))    # the outer column holds nothing that works
    long_wires(g, q_pins, rst_pin)
    return g, inputs, outputs


def at_rest():
    with Sim(build()[0]) as sim:
        return sim.settled_grid()


if __name__ == "__main__":
    grid = at_rest()
    path = Path(__file__).with_name("control.schem")
    grid.save(path)
    print(path, "size", [h - l + 1 for l, h in zip(*grid.bounds())], "blocks", len(grid.cells))
