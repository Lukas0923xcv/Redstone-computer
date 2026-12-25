"""8-bit ALU with flags. Run: python -m modules.alu.generate

Eleven planes of modules/alu/cascade.py, NAND after NAND, from y=21 down to y=1:

    0  z  operands and operation at their port x, lifted up from the ports
    1  x  NOT of each; SHR AND a(j)
    2  z  the same signals again, now sorted into one 12-wide slice per bit
    3  x  products of one bit
    4  z  per bit: g and t of the carry, u = result as it would be without a carry
    5  x  carry lookahead: k(j) = OR of g(m) t(m+1) .. t(j-1) over all m < j
    6  z  k and u, each with its complement further along the line
    7  x  both products of u XOR k; products of C
    8  z  result bits, C
    9  x  their complements, on the way to the output x
    10 z  D to its ports, NOT ZERO and C to the flags

For SUB, k is the borrow: a XOR b XOR k holds for both, only g and t swap a for NOT a.
The flag latches sit under the planes at the north side, x = 47..56.
"""
from pathlib import Path

from modules.alu.cascade import Cascade
from rsc import arch
from rsc.blocks import Grid, run_wire
from rsc.sim import Sim

MODULE = arch.ALU
BITS = 8
ROWS = range(6, 55, 2)
LIFT_END = 6            # first z of plane 0
FLAG_X = {"NZ": 51, "C": 55}
CAPTURE_Z, FLAG_Z = 12, 8


def col(bit, k):
    """x of the k-th of the six z-tracks in a slice."""
    return 12 * bit + 1 + 2 * k


def logic():
    c = Cascade(11)
    for p in MODULE.ports:
        if p.dir == "in" and p.name not in ("P1", "P2", "RST"):
            c.line(p.name, 0, p.x).sources[LIFT_END] = 7
    last = BITS - 1

    # -- 1: complements. a comes in north of the products, b south of them.
    for i in range(BITS):
        c.nand(f"na{i}", 1, None, [f"A{i}"])
        c.nand(f"nb{i}", 1, None, [f"B{i}"])
        c.nand(f"nsh{i}", 1, None, [f"A{i}", ("SHR", -1)])
    for op, z in (("ADD", 18), ("AND", 20), ("OR", 22), ("XOR", 24), ("SUB", 26)):
        c.nand(f"n{op}", 1, z, [op])

    # -- 2 and 3: one slice per bit
    for i in range(BITS):
        def s(name):
            return f"{name}.{i}"
        c.nand(s("a"), 2, col(i, 0), [f"na{i}"])
        c.nand(s("b"), 2, col(i, 1), [f"nb{i}"])
        c.nand(s("add"), 2, col(i, 2), ["nADD"])
        c.nand(s("sub"), 2, col(i, 3), ["nSUB"])
        c.nand(s("any1"), 2, col(i, 4), ["nADD", "nSUB", "nXOR", "nOR"])  # ops that use a XOR b
        c.nand(s("and1"), 2, col(i, 5), ["nAND", "nOR"])                  # ops that use a AND b
        c.nand(s("sh"), 2, col(i, 5), [f"nsh{(i + 1) % BITS}"])           # slice 7 carries SHR AND a0
        c.invert(s("~a"), s("a"), 27, 1)
        c.invert(s("~b"), s("b"), 21, -1)
        rows = {
            18: ("x1", ["a", "~b", "any1"]), 20: ("t1", ["a", "add"]), 22: ("m", ["a", "b", "and1"]),
            24: ("t2", ["b"]), 26: ("g1", ["a", "b", "add"]),
            30: ("g2", ["~a", "b", "sub"]), 32: ("t3", ["~a", "sub"]), 34: ("x2", ["~a", "b", "any1"]),
        }
        for z, (name, feeds) in rows.items():
            if i == 0 and name[0] == "t":
                continue  # no carry comes into bit 0, so nothing asks for its t
            c.nand(s(name), 3, z, [(s(f), -1) if f == "and1" else s(f) for f in feeds])
        c.nand(s("nsh"), 3, None, [(s("sh"), -1)])
        if i:  # t may be 1 for the logic operations: without any g there is no carry to pass on
            c.nand(s("t"), 4, col(i, 1), [s("t1"), s("t2"), s("t3")])
        c.nand(s("g"), 4, col(i, 2), [s("g1"), s("g2")])
        c.nand(s("u"), 4, col(i, 3), [s("x1"), s("x2"), s("m")] + ([s("nsh")] if i < last else []))

    # -- C needs ADD, SUB and SHR AND a0 further down; slice 7 has the free tracks
    for name, src, z3, x4, z5, x6 in (("ADD", "add.7", 38, 0, 8, 1), ("SUB", "sub.7", 40, 4, 10, 2)):
        c.nand(f"n{name}3", 3, z3, [src])
        c.nand(f"{name}4", 4, col(last, x4), [f"n{name}3"])
        c.nand(f"n{name}5", 5, z5, [(f"{name}4", -1 if x4 else 1)])
        c.nand(f"{name}6", 6, col(last, x6), [f"n{name}5"])
    c.nand("SH4", 4, col(last, 5), ["nsh.7"])
    c.nand("nSH5", 5, 12, [("SH4", -1)])
    c.nand("SH6", 6, col(last, 3), ["nSH5"])

    # -- 5 and 6: lookahead
    for j in range(1, BITS + 1):
        x = col(j, 0) if j < BITS else col(last, 5)
        for m in range(j):
            c.nand(f"look{m}.{j}", 5, None, [f"g.{m}"] + [f"t.{k}" for k in range(m + 1, j)])
        c.nand(f"k.{j}", 6, x, [f"look{m}.{j}" for m in range(j)])
        c.invert(f"~k.{j}", f"k.{j}", 11 if j < BITS else 19, -1)
    for i in range(BITS):
        c.nand(f"nu.{i}", 5, 6, [f"u.{i}"])
        c.nand(f"u6.{i}", 6, col(i, 4), [f"nu.{i}"])

    # -- 7 and 8: u XOR k (bit 0 has no carry in), and C
    out = {**{i: 5 for i in range(4)}, 4: 0, 5: 5, 6: 0, 7: 0}
    for i in range(BITS):
        if i:
            c.invert(f"~u6.{i}", f"u6.{i}", 9, 1)
            c.nand(f"r1.{i}", 7, 8, [f"u6.{i}", f"~k.{i}"])
            c.nand(f"r2.{i}", 7, 12, [f"~u6.{i}", f"k.{i}"])
        else:
            c.nand("r1.0", 7, 8, ["u6.0"])
        c.nand(f"d.{i}", 8, col(i, out[i]), [f"r1.{i}"] + ([f"r2.{i}"] if i else []))
    c.nand("c1", 7, 20, ["ADD6", (f"k.{BITS}", -1)])
    c.nand("c2", 7, 16, ["SUB6", (f"~k.{BITS}", -1)])
    c.nand("c3", 7, 24, ["SH6"])
    c.nand("c8", 8, col(last, 3), ["c1", "c2", "c3"])

    # -- 9 and 10: to the ports and the flags
    c.line("NZ", 10, FLAG_X["NZ"])
    for i in range(BITS):
        z = 18 + 2 * (last - i)
        c.nand(f"nd.{i}", 9, z, [f"d.{i}"])
        c.nand(f"D{i}", 10, MODULE.port(f"D{i}").x, [f"nd.{i}"]).taps.add(1)
        c.couple(f"nd.{i}", "NZ")
    c.lines["NZ"].taps.add(CAPTURE_Z + 1)
    c.nand("nc", 9, 34, ["c8"])
    c.nand("C10", 10, FLAG_X["C"], ["nc"])
    c.invert("NC", "C10", 33, -1)
    c.lines["NC"].taps.add(CAPTURE_Z + 1)

    def route(line):
        if line.name.startswith("na"):
            return lambda z: z <= 16
        if line.name.startswith("nb"):
            return lambda z: z >= 36
        return lambda z: z >= 28

    def look(line):
        return (lambda z: z >= 22) if line.name.endswith(f".{BITS}") else (lambda z: z >= 14)

    c.pack(1, ROWS, route)
    for i in range(BITS):  # next free local row south of the one that brings SHR in
        z = c.lines[f"nsh{(i + 1) % BITS}"].track
        c.lines[f"nsh.{i}"].track = max(z + 2, 42 if i == last else 36)
    c.pack(5, ROWS, look)
    return c


def lift(g, x, tee):
    """Glass ladder from the port at (x, 1, 0) up to plane 0. tee: also bring the signal out
    at (x, 1, 3), for the OR of all operations."""
    g.dust((x, 1, 1))
    for y in range(2, 15):
        block = "stone" if tee and y == 2 else "glass"
        g.dust((x, y, 2 - y % 2), block)
    if tee:
        g.repeater((x, 1, 3), "south")
    g.repeater((x, 14, 3), "south", block="glass")
    g.dust((x, 14, 4), "glass")
    g.dust((x, 15, 5), "glass")
    for y, z in ((16, 4), (17, 5), (18, 4), (19, 3), (20, 4), (21, 5)):  # y=19 keeps off plane 1
        g.dust((x, y, z), "glass")


def flags(g):
    """Two latch stages per flag:

        NOT flag -> capture latch (open while P1) -> NOR with RST -> flag latch -> port

    Both stages are locked repeaters in the columns x=51 (Z) and x=55 (C). They share the
    dust between them that feeds the locks; the open signals pass overhead at y=3.
    """
    top = arch.SOUTH_PORT_Y
    # OR of the six operations, east along z=4 and over P1
    first = min(MODULE.port(op).x for op in arch.ALU_OPS)
    taps = [(MODULE.port(op).x, 1, 4) for op in arch.ALU_OPS]
    run_wire(g, [(x, 1, 4) for x in range(first, 46)], "east", None, sources=taps)
    for p in ((46, 2, 4), (47, 3, 4), (48, 3, 4)):
        g.dust(p)
    # gate = P2 AND any operation; the torch pair at (49, y, 3..4) is the NAND
    g.dust((49, top, 1))
    g.solid((49, 1, 2))
    g.wall_torch((49, 1, 3), "south")
    g.wall_torch((49, 2, 4), "east")
    g.dust((49, 1, 4))
    g.dust((49, 1, 5))
    g.solid((49, 1, 6))
    g.wall_torch((49, 1, 7), "south")
    g.solid((49, 2, 7))
    for x in range(49, 54):
        g.dust((x, 3, FLAG_Z - 1))
    g.wall_torch((53, 2, FLAG_Z), "south")
    # P1 to the capture locks
    run_wire(g, [(47, 1, z) for z in range(1, CAPTURE_Z)], "south", 15, reserve=9)
    g.dust((47, 2, CAPTURE_Z))
    for x in range(47, 54):
        g.dust((x, 3, CAPTURE_Z + 1))
    g.wall_torch((53, 2, CAPTURE_Z), "north")
    # RST opens the flag latch directly and forces its input to 0 through the 4 rt repeater,
    # so that on release the latch is locked 2 rt before its input can come back
    for p in ((51, 1, 1), (51, 2, 2), (51, 3, 3), (51, 3, 4)):
        g.dust(p)
    g.repeater((51, 3, 5), "south")
    g.dust((51, 3, 6))
    for x in range(52, 57):
        g.dust((x, 3, 4))
    for z in range(5, 10):
        if z == 6:
            g.repeater((56, 3, z), "south", 4)
        else:
            g.dust((56, 3, z))
    for x in range(56, 50, -1):
        g.dust((x, 2, CAPTURE_Z - 2))
    g.solid((57, 2, CAPTURE_Z - 2))         # keeps it off the D0 wire diagonally below
    # latches
    for z in (CAPTURE_Z, FLAG_Z):
        g.dust((53, 1, z))
        g.repeater((52, 1, z), "west")
        g.repeater((54, 1, z), "east")
        for x in FLAG_X.values():
            g.repeater((x, 1, z), "north")
    for x in FLAG_X.values():
        g.dust((x, 1, CAPTURE_Z - 1))
        g.solid((x, 2, CAPTURE_Z - 1))      # keeps this dust off the RST wire above it
        g.solid((x, 1, CAPTURE_Z - 2))
        g.wall_torch((x, 1, CAPTURE_Z - 3), "north")
    for p in ((51, 1, 7), (51, 1, 6), (52, 1, 6)):
        g.dust(p)
    for z in range(6, 0, -1):
        g.dust((53, 1, z))
    for z in range(FLAG_Z - 1, 0, -1):
        g.dust((55, 1, z))


def build():
    """Returns (grid, inputs, outputs); ports are {name: (cell, travel direction)}."""
    g = Grid()
    ports = {"in": {}, "out": {}}
    for p in MODULE.ports:
        ports[p.dir][p.name] = cell, travel = MODULE.cell(p)
        g.repeater(cell, travel)
        if p.dir == "in" and p.name not in ("P1", "P2", "RST"):
            lift(g, p.x, p.name in arch.ALU_OPS)
    flags(g)
    logic().build(g)
    return g, ports["in"], ports["out"]


if __name__ == "__main__":
    grid, inputs, outputs = build()
    with Sim(grid) as sim:
        grid = sim.settled_grid()
    path = Path(__file__).with_name("alu.schem")
    grid.save(path)
    print(path, "size", [h - l + 1 for l, h in zip(*grid.bounds())], "blocks", len(grid.cells))
