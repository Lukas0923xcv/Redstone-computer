"""Writes the input of place.cpp.

    python -m console.modules.alu.search.spec slice 8 16        height, depth of the box
    python -m console.modules.alu.search.spec west 8 16 8       height, depth, columns
    python -m console.modules.alu.search.spec east 8 16 10

The ends are searched against the finished bit slices next to them (layout_slice.txt).
place.cpp prints a layout; one with "miss 0" and no unplaced part is complete.
"""
import sys
from pathlib import Path

from console.modules.alu.layout import read, repeat, up
from console.modules.alu.netlist import EAST, PITCH, ROWS, SLICE, WEST
from rsc.blocks import add

HERE = Path(__file__).resolve().parent.parent
STRONG = 2      # most dust between a source and the side of a comparator


def part_line(name, p, xs, face=-1):
    ref = p.input or "-"
    if p.kind in ("in", "out"):
        tail = f"{face} {' '.join(p.outputs)} at {' '.join(map(str, xs))}"
    else:
        tail = " ".join(p.outputs)
    return f"part {name} {p.kind} {ref} {p.side or '-'} {int(p.amp)} {tail}"


def slice_spec(h, z):
    out = [f"box {PITCH} {h} {z} 1 {STRONG}"]
    nets = dict.fromkeys(n.split("@")[0].split(":")[0] for p in SLICE.values()
                         for n in (p.input, p.side, *p.outputs) if n)
    out += [f"net {n} 0 0 {int(n == 'N')}" for n in nets if n not in ROWS]
    out += [f"net {n} 1 1 1" for n in ROWS]
    out += [part_line(n, p, range(0, PITCH, 2), 0 if p.kind == "in" else -1) for n, p in SLICE.items()]
    return out


def end_spec(which, h, z, columns, keep=2):
    """The end section next to `keep` finished slices."""
    west = which == "west"
    parts = WEST if west else EAST
    first = 0 if west else 8 - keep
    done = repeat(read(HERE / "layout_slice.txt", SLICE), keep, PITCH, ROWS, columns if west else 0)
    width = columns + keep * PITCH

    def rename(net):
        base, dot, i = net.partition(".")
        i = int(i) + first if dot else None
        return "SH0" if (base, i) == ("o", -1) else f"{base}.{i}" if dot else net

    done.parts = {n: (p._replace(input=p.input and rename(p.input), side=p.side and rename(p.side),
                                 outputs=tuple(map(rename, p.outputs))), s)
                  for n, (p, s) in done.parts.items()}
    dust = {}
    for n, cells in done.dust.items():
        dust.setdefault(rename(n), set()).update(cells)
    done.dust = dust
    pins = done.pins()
    if west:                      # these two leave the box on the other side
        done.dust.pop("NZ")
    done.trim()
    if not west:                  # keep what the flags need up to the last column
        pass
    inside = {n: {c for c in cells if 0 <= c[0] < width} for n, cells in done.dust.items()}
    nets = dict.fromkeys(n.split("@")[0] for p in parts.values() for n in (p.input, p.side, *p.outputs) if n)
    nets |= dict.fromkeys(inside) | dict.fromkeys(n for n, *_ in pins)
    out = [f"box {width} {h} {z} 0 {STRONG}",
           f"limit {1 if west else width - columns - 2} {columns + 1 if west else width - 2}"]
    out += [f"net {n} 0 0 0" for n in nets]
    lo, hi = (1, columns + 5) if west else (width - columns - 6, width - 2)
    out += [part_line(n, p, range(lo + lo % 2, hi + 1, 2)) for n, p in parts.items()]
    out += [part_line(n, p, [0]) for n, (p, _) in done.parts.items()]
    for n, (p, s) in done.parts.items():
        out.append(f"fix part {n} {' '.join(map(str, s.pos))} {s.travel} {int(s.through)} {s.side} {int(s.side_through)}")
    solids = done.solids()
    own = {up(c, -1) for cells in inside.values() for c in cells}
    for n, cells in inside.items():
        out += [f"fix dust {n} {x} {y} {z}" for x, y, z in sorted(cells)]
        links = done.links(n, solids)
        lids = {up(min(c, q, key=lambda v: v[1])) for c in cells for q in links[c] if q[1] != c[1]}
        out += [f"fix air {x} {y} {z}" for x, y, z in sorted(lids) if x < width]
    out += [f"fix block {x} {y} {z}" for x, y, z in sorted(done.blocks - own) if 0 <= x < width]
    return out


if __name__ == "__main__":
    what, *numbers = sys.argv[1:]
    numbers = [int(n) for n in numbers]
    print("\n".join(slice_spec(*numbers) if what == "slice" else end_spec(what, *numbers)))
