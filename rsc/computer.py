"""Joins the modules and the wiring, and runs the result in lockstep with the emulator.

    python -m rsc.computer programs/fibonacci.asm            compare after every instruction
    python -m rsc.computer programs/fibonacci.asm -o x.schem write the whole computer
"""
import argparse
import importlib
from functools import lru_cache
from pathlib import Path

from . import arch, isa
from .assembler import assemble
from .blocks import Grid, load
from .emulator import Machine
from .interconnect import build as build_wiring
from .interconnect import plan
from .sim import Sim

ROOT = Path(__file__).resolve().parent.parent
FIRST_P1 = 19   # rt from pressing START to P1 at the clock's port, measured by the clock's tests
ORDER = ["clock", "pc", "rom", "decoder", "regfile", "ram", "display", "alu"]


@lru_cache
def at_rest(name):
    """A part on its own, settled with all inputs 0 and with every register and byte 0.

    For modules that is the delivered schematic, which their tests compare with the generator.
    Joining parts that are not at rest would send switch-on glitches into the write strobes.
    """
    if name != "wiring":
        return load(ROOT / "modules" / name / f"{name}.schem")
    with Sim(build_wiring()) as sim:
        return sim.settled_grid()


def build(words, modules=ORDER, spacing=None):
    """Grid of the wiring plus the named modules, with the clock at the given phase spacing.

    A module that is left out is replaced by its port repeaters, so it drives 0 everywhere.
    """
    g, p = Grid(), plan()
    g.paste(at_rest("wiring"))
    for name, m in arch.MODULES.items():
        if name in modules:
            if name in ("rom", "clock"):   # no storage that a glitch could set
                generate = importlib.import_module(f"modules.{name}.generate")
                part = generate.build(words if name == "rom" else spacing)[0]
                with Sim(part) as sim:
                    part = sim.settled_grid()
            else:
                part = at_rest(name)
            g.paste(part, p.origin[name])
        else:
            for port in m.ports:
                g.repeater(*p.port_cell((name, port.name)))
    return g


def at(module, cell):
    return tuple(a + b for a, b in zip(plan().origin[module], cell))


def register_cells():
    """Storage repeaters of r1..r7, both copies. They hold the inverted bit."""
    from modules.regfile.generate import CELL_A, CELL_B, CELL_X, word_rows
    return [[[at("regfile", (CELL_X[b], y, word_rows(w)[1] - 1)) for b in range(8)]
             for w in range(1, 8)] for y in (CELL_A, CELL_B)]


def ram_cells():
    from modules.ram.generate import BASE, BIT, PAIR, WORDS, X0
    return [[at("ram", (X0 + BIT * b + 2, BASE[a // WORDS] + 1,
                        PAIR * (a % WORDS // 2) + (7 if a % 2 else 1))) for b in range(8)]
            for a in range(isa.RAM_BYTES)]


def expected_nets(m, stored_flags=True):
    """Value of every net while the instruction at m.pc has settled, just before P1."""
    word = m.rom[m.pc]
    name, v = isa.decode(word)
    a, b = m.regs[word >> 6 & 7], m.regs[word >> 3 & 7]
    after = Machine(m.rom, list(m.regs), list(m.ram), m.pc, m.z, m.c)
    if name in isa.WRITES_RD:
        after.rom[m.pc] = word & ~(7 << 9) | 1 << 9   # same instruction, result into r1
        after.step()
        d = after.regs[1]
    else:
        d = 0
    out = {n: 0 for n in ("P1", "P2", "P3", "RST")}
    out |= {op: int(name == op) for op in ("JMP", "BZ", "BC", *isa.ALU)}
    out |= {"HALT": int(name == "HLT"), "RWE": int(name in isa.WRITES_RD),
            "OUTE": int(name == "OUT"), "MRE": int(name == "LD"), "MWE": int(name == "ST")}
    out |= {"Z": m.z, "C": m.c}
    for bus, value, width in (("PC", m.pc, 6), ("I", word, 16), ("A", a, 8), ("B", b, 8), ("D", d, 8)):
        out |= {f"{bus}{i}": value >> i & 1 for i in range(width)}
    return out


class Mismatch(AssertionError):
    pass


class Computer:
    """A build in the simulator next to the emulator running the same ROM."""

    def __init__(self, words, modules=ORDER, spacing=None, **kw):
        from modules.clock.generate import RESET, SPACING, START
        self.modules, self.model = modules, Machine(words)
        self.cycle = sum({**SPACING, **(spacing or {})}.values())
        self.grid = build(words, modules, spacing)
        self.sim = Sim(self.grid, **{"redpiler": True, **kw})
        self.buttons = {"START": at("clock", START), "RESET": at("clock", RESET)}
        p = plan()
        # A net shows its value at any receiving port, after its whole wire.
        self.net_cells = {n: [p.port_cell(s)[0] for s in sinks] for n, (_, sinks) in p.nets.items()}
        self.instructions = 0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.sim.close()

    def press(self, button):
        self.sim.use(self.buttons[button])

    def byte(self, cells, invert=False):
        return sum((lv > 0) != invert and 1 << i for i, lv in enumerate(self.sim.get(cells)))

    def check(self):
        """Compare everything that exists in this build with the emulator."""
        m, bad = self.model, []
        want = expected_nets(m)
        cells = [(n, c) for n, cs in self.net_cells.items() for c in cs]
        for (n, c), level in zip(cells, self.sim.get([c for _, c in cells])):
            if (level > 0) != bool(want[n]):
                bad.append(f"net {n} at {c} is {int(level > 0)}, expected {want[n]}")
        if "regfile" in self.modules:
            for copy, regs in zip("AB", register_cells()):
                levels = self.sim.get([c for r in regs for c in r])
                for i in range(7):
                    got = sum((levels[8 * i + b] == 0) << b for b in range(8))
                    if got != m.regs[i + 1]:
                        bad.append(f"r{i + 1} copy {copy} is {got}, expected {m.regs[i + 1]}")
        if "ram" in self.modules:
            levels = self.sim.get([c for r in ram_cells() for c in r])
            for i in range(32):
                got = sum((levels[8 * i + b] > 0) << b for b in range(8))
                if got != m.ram[i]:
                    bad.append(f"RAM[{i}] is {got}, expected {m.ram[i]}")
        if "display" in self.modules and self.shown() != m.display:
            bad.append(f"display shows {self.shown()}, expected {m.display}")
        if bad:
            raise Mismatch(f"before instruction {self.instructions + 1} "
                           f"({isa.disassemble(m.rom[m.pc])} at {m.pc}):\n  " + "\n  ".join(bad[:12]))

    def shown(self):
        """The number on the lamps, or a description of a picture that is not a number."""
        from modules.display.generate import lamps
        from modules.display.logic import SEGMENTS
        groups, digits = lamps(), []
        levels = iter(self.sim.get([at("display", c) for cells in groups.values() for c in cells]))
        lit = {key: {next(levels) > 0 for _ in cells} for key, cells in groups.items()}
        for digit in range(3):
            if any(len(v) > 1 for (d, _), v in lit.items() if d == digit):
                return "partly lit segments"
            on = "".join(s for s in "abcdefg" if lit[digit, s] == {True})
            digits.append({**{s: str(d) for d, s in SEGMENTS.items()}, "": " "}.get(on, "?"))
        text = "".join(digits)
        return int(text) if text.strip().isdigit() and " " not in text.strip() else text

    def start(self):
        """Press START and stop 1 rt before the first P1."""
        self.press("START")
        self.sim.tick(FIRST_P1 - 1)

    def step(self):
        """Let one instruction finish; stop again 1 rt before the next P1 is due."""
        self.sim.tick(self.cycle)
        self.model.step()
        self.instructions += 1

    def run(self, limit=2000):
        """From reset to HLT, comparing before every instruction. Returns the instruction count."""
        self.check()
        self.start()
        self.check()
        while not self.model.halted:
            if self.instructions >= limit:
                raise RuntimeError(f"no HLT within {limit} instructions")
            self.step()
            self.check()
        for _ in range(3):   # the halted machine must not move any more
            self.sim.tick(self.cycle)
            self.check()
        return self.instructions


def main():
    ap = argparse.ArgumentParser(description="Build the computer with a program in its ROM.")
    ap.add_argument("source")
    ap.add_argument("-o", "--output", help="write a .schem instead of running")
    a = ap.parse_args()
    words = assemble(Path(a.source).read_text())
    if a.output:
        with Sim(build(words)) as sim:
            grid = sim.settled_grid()
        grid.save(a.output)
        print(a.output, "bounds", *grid.bounds(), "blocks", len(grid.cells))
        return
    with Computer(words) as c:
        n = c.run()
        print(f"{n} instructions match the emulator, display history {c.model.outputs}")


if __name__ == "__main__":
    main()
