"""Word-addressed storage array: the sizing prototype behind the RAM and register file boxes.

One bit is a repeater held by a second repeater from the side (the vanilla repeater lock)
followed by a subtracting comparator that only passes the bit while its word is read.

    z+0  data dust          word line W hangs above z+0 (torch over the lock input)
    z+1  latch   <- lock
    z+2  gate    <- NOT R   word line R hangs above z+3
    z+3  output dust

Words come in mirrored pairs that share the output dust, 10 blocks per pair. Bits are 8 apart
in x: data line at x+0, latch column at x+2, output line at x+6.

Ports: d<i> in, w<n> in (1 = follow d), r<n> in (1 = drive q), q<i> out (OR of read words).
"""
from pathlib import Path

from rsc.blocks import Grid, run_wire
from rsc.sim import Sim

BIT = 8
PAIR = 10


def build(words=8, bits=8):
    g, inputs, outputs = Grid(), {}, {}
    end = BIT * bits
    data_rows, out_rows = [], []
    for w in range(words):
        z = PAIR * (w // 2)
        data, latch, gate, w_lane, r_lane, away, travel = (
            (0, 1, 2, 0, 3, "south", "south") if w % 2 == 0 else (8, 7, 6, 8, 5, "north", "north"))
        back = {"south": "north", "north": "south"}[away]
        data_rows.append(z + data)
        for b in range(bits):
            x = BIT * b
            g.dust((x + 1, 1, z + data))
            g.dust((x + 2, 1, z + data))
            g.repeater((x + 2, 1, z + latch), travel)
            g.repeater((x + 3, 1, z + latch), "west")
            g.dust((x + 4, 1, z + latch))
            g.comparator((x + 2, 1, z + gate), travel)
            g.dust((x + 3, 1, z + gate))
        for name, lane, row, hang, tap in (("w", w_lane, latch, away, 4), ("r", r_lane, gate, back, 3)):
            port = (-2, 3, z + lane)
            g.repeater(port, "east")
            inputs[f"{name}{w}"] = (port, "east")
            taps = [BIT * b + tap for b in range(bits)]
            run_wire(g, [(x, 3, z + lane) for x in range(-1, taps[-1] + 1)], "east", 15,
                     keep_dust=[(x, 3, z + lane) for x in taps])
            for x in taps:
                g.wall_torch((x, 2, z + row), hang)
    for z in range(0, PAIR * ((words + 1) // 2), PAIR):
        out_rows.append(z + 4)
        for b in range(bits):
            x = BIT * b
            for dz in (3, 4, 5):
                g.dust((x + 2, 1, z + dz))
            g.repeater((x + 3, 1, z + 4), "east")
            g.dust((x + 4, 1, z + 4))
            g.dust((x + 5, 1, z + 4))
    last = max(data_rows)
    for b in range(bits):
        x = BIT * b
        g.repeater((x, 1, last + 2), "north")
        inputs[f"d{b}"] = ((x, 1, last + 2), "north")
        run_wire(g, [(x, 1, z) for z in range(last + 1, -1, -1)], "north", 15,
                 keep_dust=[(x, 1, z) for z in data_rows], reserve=3)
        # Sources reach the line two dust further on, so ask for two levels in hand.
        run_wire(g, [(x + 6, 1, z) for z in range(out_rows[0], last + 2)], "south", None,
                 sources=[(x + 6, 1, z) for z in out_rows], reserve=3)
        g.repeater((x + 6, 1, last + 2), "south")
        outputs[f"q{b}"] = ((x + 6, 1, last + 2), "south")
    return g, inputs, outputs


if __name__ == "__main__":
    grid, inputs, outputs = build()
    with Sim(grid) as sim:
        grid = sim.settled_grid()
    path = Path(__file__).with_name("memory_cell_8x8.schem")
    grid.save(path)
    print(path, "size", [h - l + 1 for l, h in zip(*grid.bounds())], "blocks", len(grid.cells))
