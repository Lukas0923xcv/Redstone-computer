"""Search for a small box and write placement.py.

    python -m console.modules.clock.search.run [seconds per box] [seed]

Compiles place.cpp with g++, gives it every part in all orientations and tries the boxes in
BOXES. A box for which nothing is found keeps its old entry. The result is checked by
generate.assemble and by the tests, so a mistake in the search cannot reach the schematic.
"""
import json
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

from .. import parts
from ..generate import CLOCK_PARTS, LINES, PORTS, arch
from ..layout import DIRS, Layout, step

HERE = Path(__file__).parent
TARGET = HERE.parent / "placement.py"
# Box and line lengths. The second and third are for longer cycles than the default.
BOXES = [((18, 8, 14), {"l1": 5, "l2": 3, "l3": 1, "l4": 4, "l5": 1, "reset": 11}),
         ((18, 8, 16), {"l1": 6, "l2": 4, "l3": 2, "l4": 5, "l5": 2, "reset": 11}),
         ((20, 8, 16), {"l1": 8, "l2": 6, "l3": 2, "l4": 6, "l5": 2, "reset": 11})]


def describe(lines):
    """All parts as text. Dust cells carry their net and what drives them: 0 nothing, 1 full
    level, 2 + n a comparator that reads net n."""
    nets, out = {}, []

    def number(net):
        return nets.setdefault(net, len(nets))

    def emit(part):
        lo = [min(p[i] for p in part.cells) for i in range(3)]
        board, rows = Layout((99, 99, 99)), []
        board.cells = dict(part.cells)
        for p, what in part.cells.items():
            kind = {"solid": 1, "dust": 2, "torch": 4}.get(what[0], 3)
            net = driver = 0
            if kind == 2:
                net = number(what[1])
                for d in DIRS:
                    q = board.cells.get(step(p, d, -1), " ")
                    if q[0] in ("repeater", "comparator") and q[1] == d or q[0] == "torch":
                        rear = board.cells[step(p, d, -2)] if q[0] == "comparator" else " "
                        driver = 2 + number(rear[1]) if rear[-1] in ("sh", "q2", "l3o") else 1
            rows.append((p, kind, net, driver))
        far = [p for p in part.dustless if part.cells.get(p, " ")[0] != "dust"]
        out.append(f"{len(rows)} {len(far)} {len(part.open)}")
        for p, *rest in [*rows, *((p,) for p in far), *((p,) for p in part.open)]:
            out.append(" ".join(str(v) for v in [*(a - b for a, b in zip(p, lo)), *rest]))

    made = {"reset": parts.reset(145, lines["reset"])}
    made |= {n: f() for n, f in CLOCK_PARTS.items()}
    made |= {n: parts.hairpin(*LINES[n], 4 * (2 * lines[n] + 1), lines[n]) for n in LINES}
    for name, part in made.items():
        out.append(f"{name} 0 8")
        for mirror in (False, True):
            for turns in range(4):
                emit(part.moved((0, 0, 0), turns, mirror))
    for name, net in PORTS.items():
        out.append(f"{name} 1 2")
        for face in (0, 2):
            emit(parts.port(net, face, name in arch.CLOCK.outs))
    return "\n".join([f"{len(made) + len(PORTS)} {len(nets)}", " ".join(nets), *out])


def search(program, size, lines, seconds, seed):
    text = subprocess.run([program, *map(str, size), str(seed), str(seconds), str(min(seconds, 80))],
                          input=describe(lines), text=True, capture_output=True, check=True)
    print(text.stderr, end="")
    if not text.stdout:
        return None
    head, *wires = [p.split() for p in text.stdout.strip().splitlines()[-1].split("|")]
    placed = {n: list(map(int, v)) for n, *v in (p.split(",") for p in head[4:])}
    return {"size": size, "lines": lines,
            "parts": {n: ((x, y, z), o % 4, o >= 4) for n, (x, y, z, o) in placed.items() if n not in PORTS},
            "ports": {n: (placed[n][0], bool(placed[n][3])) for n in PORTS},
            "wires": {w[0]: " ".join(w[1:]) for w in wires}}


def write(entries):
    gap = ",\n               "
    text = ('"""Where the parts and the wires sit. Written by search/run.py, smallest box first.\n\n'
            "lines: repeaters going out in each hairpin line, and the turn column of the reset line.\n"
            "parts: lowest corner, clockwise turns, mirrored. ports: x, on the south face.\n"
            'wires: dust cells x,y,z that join the parts, per net.\n"""\nPLACEMENTS = [\n')
    for e in sorted(entries, key=lambda e: e["size"][0] * e["size"][1] * e["size"][2]):
        ports = [f'"{n}": {v}' for n, v in e["ports"].items()]
        wires = []
        for net, cells in e["wires"].items():
            rows = textwrap.wrap(cells, 80)
            rows = [r + " " for r in rows[:-1]] + rows[-1:]
            wires.append(f'"{net}": ' + ("\n" + " " * 21).join(f'"{r}"' for r in rows))
        text += (f'    {{"size": {e["size"]}, "lines": {json.dumps(e["lines"])},\n'
                 f'     "parts": {{' + gap.join(f'"{n}": {v}' for n, v in e["parts"].items()) + "},\n"
                 f'     "ports": {{' + gap.join([", ".join(ports[:5]), ", ".join(ports[5:])]) + "},\n"
                 f'     "wires": {{' + gap.join(wires) + "}},\n")
    TARGET.write_text(text + "]\n")


if __name__ == "__main__":
    from ..placement import PLACEMENTS
    seconds, seed = (int(v) for v in (sys.argv[1:] + ["160", "1"][len(sys.argv) - 1:]))
    old = {json.dumps(e["lines"]): e for e in PLACEMENTS}
    with tempfile.TemporaryDirectory() as tmp:
        program = f"{tmp}/place"
        subprocess.run(["g++", "-O3", "-std=c++17", "-o", program, HERE / "place.cpp"], check=True)
        for size, lines in BOXES:
            found = search(program, size, lines, seconds, seed)
            if found:
                old[json.dumps(lines)] = found
    write(old.values())
