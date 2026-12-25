"""Fills the generated blocks of ARCHITECTURE.md: python -m rsc.docs"""
import json
import re
from pathlib import Path

from modules.clock.generate import SPACING

from . import arch, isa, timing
from .interconnect import plan
from .measured import delay

PATH = Path(__file__).resolve().parent.parent / "ARCHITECTURE.md"


def table(head, rows):
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
                     + ["| " + " | ".join(str(c) for c in r) + " |" for r in rows])


def bits(xs):
    return ", ".join(map(str, xs))


def groups(module):
    """Consecutive ports of one bus become one row."""
    out = []
    for p in module.ports:
        name = re.sub(r"\d+$", "", p.name)
        if name != p.name and out and out[-1][0] == name:
            out[-1][1].append(p)
        else:
            out.append((name, [p]))
    return out


def opcodes():
    form = {"imm": "imm8", "target": "addr6", "mem": "[ra]"}
    effect = {
        "NOP": "nothing", "ADD": "rd = ra + rb", "SUB": "rd = ra - rb", "AND": "rd = ra & rb",
        "OR": "rd = ra \\| rb", "XOR": "rd = ra ^ rb", "SHR": "rd = ra >> 1", "LDI": "rd = imm8",
        "LD": "rd = RAM[ra mod 32]", "ST": "RAM[ra mod 32] = rb", "OUT": "display = ra",
        "JMP": "PC = addr6", "BZ": "PC = addr6 if Z", "BC": "PC = addr6 if C",
        "HLT": "stop, PC stays on HLT"}
    carry = {"ADD": "carry out", "SUB": "1 if ra >= rb", "AND": "0", "OR": "0", "XOR": "0",
             "SHR": "old bit 0"}
    rows = [(f"{c:04b}", n, ", ".join(form.get(k, k) for k in kinds) or "none", effect[n],
             "result = 0" if n in carry else "kept", carry.get(n, "kept"))
            for n, (c, kinds) in isa.OPS.items()]
    rows.append(("1111", "reserved", "none", "behaves as NOP", "kept", "kept"))
    return table(["Opcode", "Name", "Operands", "Effect", "Z", "C"], rows)


def floorplan():
    p = plan()
    rows = [(arch.MODULES[n].title, arch.MODULES[n].row, "x".join(map(str, arch.MODULES[n].size)),
             str(lo), str(hi)) for n, (lo, hi) in p.boxes().items()]
    x, y, z = p.size()
    rows.append(("Wiring channel", "middle", f"{x}x6x{p.south_z - p.channel_z}",
                 str((0, 0, p.channel_z)), str((x - 1, 5, p.south_z - 1))))
    return (table(["Module", "Row", "Size x, y, z", "Minimum corner", "Maximum corner"], rows)
            + f"\n\nWhole computer: {x}x{y}x{z} blocks, {p.track_count} wiring tracks.")


def ports():
    out = []
    for m in arch.MODULES.values():
        z = m.size[2] - 1 if m.row == "north" else 0
        y = arch.NORTH_PORT_Y if m.row == "north" else arch.SOUTH_PORT_Y
        rows = []
        for name, ps in groups(m):
            xs = [p.x for p in ps]
            label = f"{name}{ps[0].name[len(name):]}..{ps[-1].name[len(name):]}" if len(ps) > 1 else name
            rows.append((label, ps[0].dir, bits(xs), ps[0].note))
        out.append(f"### {m.title} (`{m.name}`)\n\nBox {m.size[0]}x{m.size[1]}x{m.size[2]}. "
                   f"All ports at y = {y}, z = {z}.\n\n"
                   + table(["Port", "Direction", "x, in bit order as named", "Meaning"], rows)
                   + "\n\n" + table(["From", "To", "Max rt", "Condition"],
                                    [(a, b, d, note) for a, b, d, note in m.arcs])
                   + ("\n\n" + "\n".join(f"- {n}" for n in m.notes) if m.notes else ""))
    return "\n\n".join(out)


def clocking():
    wires = json.loads(timing.RESULT.read_text())
    planned, needed = timing.phases(wires), timing.phases(wires, delay)
    rows = [(k, gap, needed[k][0], SPACING[k], needed[k][1]) for k, (gap, _, _) in planned.items()]
    sums = [sum(r[i] for r in rows) for i in (1, 2, 3)]
    rows.append(("Full cycle", *sums, f"{sums[2] / 10:.1f} s per instruction at 20 TPS"))
    return table(["Spacing", "Full budgets, rt", "Measured delays, rt", "Used, rt",
                  "Limit set by"], rows)


def wire_delays():
    wires = json.loads(timing.RESULT.read_text())
    seen = {}
    for d, sinks in wires.items():
        for s, rt in sinks.items():
            key = tuple(re.sub(r"\d+$", "", n) if n != "pc.PC" else n for n in (d, s))
            seen.setdefault(key, []).append(rt)
    rows = [(f"{a}", f"{b}", min(v) if min(v) == max(v) else f"{min(v)} to {max(v)}")
            for (a, b), v in sorted(seen.items())]
    return table(["Driver", "Sink", "rt"], rows)


BLOCKS = {"opcodes": opcodes, "floorplan": floorplan, "ports": ports, "clocking": clocking,
          "wires": wire_delays}


def render(text):
    for name, fn in BLOCKS.items():
        begin, end = f"<!-- generated:{name} -->", "<!-- end -->"
        text, n = re.subn(re.escape(begin) + ".*?" + re.escape(end),
                          lambda _: f"{begin}\n{fn()}\n{end}", text, flags=re.S)
        assert n == 1, name
    return text


if __name__ == "__main__":
    PATH.write_text(render(PATH.read_text()))
