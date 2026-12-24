"""Two-level AND-OR array out of dust and hanging torches.

Three layers of parallel dust lines, each on its own row of blocks:

    y=5  literal lines along x (dust y=5 on blocks y=4)
    y=3  product lines along z (dust y=3 on blocks y=2)
    y=1  output lines along x  (dust y=1 on blocks y=0)

A torch hanging off a line's block, directly above the dust of the next layer, switches that
dust on while the line is off. So a product line carries NOT(AND of its literals) and an
output line carries the OR of its products. Two torch delays whatever the size, plus
repeaters. Only dust, torches and repeaters: no quasi-connectivity, no update order.
"""
from .blocks import Grid, run_wire

FIRST_PRODUCT = 6


def pla(inputs, outputs, input_pitch=4, output_pitch=2):
    """inputs: names. outputs: {name: [{input: 0/1, ...}, ...]} as sums of products.

    Returns (grid, input ports, output ports); ports are {name: (cell, travel direction)}.
    """
    g = Grid()
    products = []
    for terms in outputs.values():
        products += [t for t in terms if t not in products]
    lit_z = {}
    for i, name in enumerate(inputs):
        lit_z[name, 1], lit_z[name, 0] = i * input_pitch, i * input_pitch + 2
    out_z0 = len(inputs) * input_pitch + 2
    out_z = {name: out_z0 + output_pitch * i for i, name in enumerate(outputs)}
    prod_x = [FIRST_PRODUCT + 2 * i for i in range(len(products))]
    last_x = prod_x[-1] + 2

    in_ports, out_ports = {}, {}
    for name in inputs:
        z = lit_z[name, 1]
        g.repeater((0, 5, z), "east")
        in_ports[name] = ((0, 5, z), "east")
        for p in ((1, 5, z), (1, 5, z + 1), (1, 5, z + 2), (2, 5, z + 2)):
            g.dust(p)
        g.solid((3, 5, z + 2))
        g.wall_torch((4, 5, z + 2), "east")
        for bit, start, level in ((1, 2, 14), (0, 5, 15)):
            lz = lit_z[name, bit]
            taps = [x for x, t in zip(prod_x, products) if t.get(name) == bit]
            if taps:
                run_wire(g, [(x, 5, lz) for x in range(start, taps[-1] + 1)], "east", level,
                         keep_dust=[(x, 5, lz) for x in taps])
            for x in taps:
                g.wall_torch((x, 4, lz + 1), "south")

    for x, term in zip(prod_x, products):
        sources = [(x, 3, lit_z[n, b] + 1) for n, b in term.items()]
        taps = [(x, 3, out_z[o]) for o, terms in outputs.items() if term in terms]
        first, last = min(s[2] for s in sources), max(t[2] for t in taps)
        run_wire(g, [(x, 3, z) for z in range(first, last + 1)], "south", None,
                 keep_dust=taps, sources=sources)
        for _, _, z in taps:
            g.wall_torch((x + 1, 2, z), "east")

    for name, terms in outputs.items():
        z = out_z[name]
        sources = [(x + 1, 1, z) for x, t in zip(prod_x, products) if t in terms]
        run_wire(g, [(x, 1, z) for x in range(sources[0][0], last_x)], "east", None,
                 sources=sources)
        g.repeater((last_x, 1, z), "east")
        out_ports[name] = ((last_x, 1, z), "east")
    return g, in_ports, out_ports


def minterms(names, fn):
    """All input combinations for which fn(**bits) is true, as products."""
    rows = []
    for v in range(1 << len(names)):
        bits = {n: v >> i & 1 for i, n in enumerate(names)}
        if fn(**bits):
            rows.append(bits)
    return rows
