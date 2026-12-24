"""Single source of truth for modules, ports, nets and the floor plan.

ARCHITECTURE.md's tables are generated from this file (python -m rsc.docs), and
tests/test_arch.py checks it. Changing anything here is an interface change.

All module coordinates are relative to the module's own minimum corner (x east, y up,
z south). North-row modules face the wiring channel with their south side, south-row modules
with their north side. Delays are in redstone ticks (rt, 1 rt = 0.1 s).
"""
from dataclasses import dataclass, field

NORTH_PORT_Y = 5  # north-row ports: dust level of the upper wiring layer
SOUTH_PORT_Y = 1  # south-row ports: dust level of the lower wiring layer
PULSE = 8         # width of P1, P2 and P3 at the clock's output ports


@dataclass
class Port:
    name: str   # bus bits are NAME0, NAME1, ... with bit 0 the least significant
    dir: str    # "in" or "out", seen from the module
    x: int      # relative x; y and z follow from the row
    note: str = ""


@dataclass
class Module:
    name: str
    title: str
    row: str                     # "north" or "south"
    size: tuple                  # x, y, z
    ports: list
    arcs: list                   # (from, to, max rt, meaning)
    notes: list = field(default_factory=list)
    origin: tuple = None         # filled in by place()

    def cell(self, port):
        """Port cell relative to the module, and the direction its signal travels."""
        out = port.dir == "out"
        if self.row == "north":
            return (port.x, NORTH_PORT_Y, self.size[2] - 1), "south" if out else "north"
        return (port.x, SOUTH_PORT_Y, 0), "north" if out else "south"

    def port(self, name):
        return next(p for p in self.ports if p.name == name)


def make_ports(row, *groups, start=2):
    """groups: (name, dir, bits or None, note). Ports sit 2 apart in the order given;
    north-row ports on even x and south-row ports on odd x."""
    x, out = start + (row == "south"), []
    for name, direction, bits, note in groups:
        for i in ([None] if bits is None else bits):
            out.append(Port(name if i is None else f"{name}{i}", direction, x, note))
            x += 2
    return out


ALU_OPS = ["ADD", "SUB", "AND", "OR", "XOR", "SHR"]
B8, B6, B5 = range(8), range(6), range(5)

CLOCK = Module("clock", "Clock and reset", "north", (32, 24, 40), make_ports(
    "north",
    ("P1", "out", None, "phase 1, capture: 8 rt pulse, open while 1"),
    ("P2", "out", None, "phase 2, commit data: 8 rt pulse, open while 1"),
    ("P3", "out", None, "phase 3, commit PC: 8 rt pulse, open while 1"),
    ("RST", "out", None, "1 while resetting"),
    ("HALT", "in", None, "1 = stop before the next P1"), start=20),
    [("HALT", "phase gate", 4, "HALT must be stable this long before P1 is due")],
    ["START is a stone button at (0, 2, 12) and RESET one at (0, 2, 16), both facing west.",
     "START is ignored while running and while RST is 1.",
     "RST stays 1 for one full cycle plus 48 rt, so a pulse still in the loop dies first."])

PC = Module("pc", "Program counter and branching", "north", (48, 32, 48), make_ports(
    "north",
    ("P1", "in", None, "open the next-PC latch"),
    ("P3", "in", None, "open the PC latch"),
    ("RST", "in", None, "1 = clear PC to 0"),
    ("Z", "in", None, "zero flag"),
    ("C", "in", None, "carry flag"),
    ("JMP", "in", None, "1 = always take the target"),
    ("BZ", "in", None, "1 = take the target if Z"),
    ("BC", "in", None, "1 = take the target if C"),
    ("T", "in", B6, "branch target, instruction bits 5..0"),
    ("PC", "out", B6, "current program counter")),
    [("P3", "PC", 6, "rising P3 to stable PC"),
     ("T, JMP, BZ, BC, Z, C", "next-PC latch", 10, "setup before P1 rises"),
     ("PC", "next-PC latch", 26, "PC + 1 ready after a PC change, setup before P1 rises"),
     ("P1", "next-PC latch", 6, "falling P1 to closed latch; hold the inputs that long"),
     ("RST", "PC", 24, "RST = 1 to PC = 0")])

ROM = Module("rom", "Program ROM", "north", (72, 40, 56), make_ports(
    "north",
    ("A", "in", B6, "word address"),
    ("I", "out", range(16), "instruction word")),
    [("A", "I", 24, "address to stable instruction")],
    ["Purely combinational. An empty word reads as 0x0000 (NOP).",
     "Each stored 1 is one torch, so the assembler only decides which torches exist."])

DECODER = Module("decoder", "Instruction decoder and control", "north", (72, 32, 48), make_ports(
    "north",
    ("I", "in", [*range(8), *range(12, 16)], "instruction bits 7..0 and 15..12"),
    ("HALT", "out", None, "1 for HLT"),
    ("JMP", "out", None, "1 for JMP"),
    ("BZ", "out", None, "1 for BZ"),
    ("BC", "out", None, "1 for BC"),
    ("RWE", "out", None, "1 if the instruction writes rd"),
    ("D", "out", B8, "immediate for LDI, otherwise 0 (shared bus)"),
    *[(op, "out", None, f"1 for {op}") for op in ALU_OPS],
    ("OUTE", "out", None, "1 for OUT"),
    ("MRE", "out", None, "1 for LD"),
    ("MWE", "out", None, "1 for ST")),
    [("I", "every output", 12, "instruction to stable controls")],
    ["Opcode 15 must behave like NOP: every output 0."])

RAM = Module("ram", "RAM", "north", (96, 40, 56), make_ports(
    "north",
    ("A", "in", B5, "byte address, ra bits 4..0"),
    ("W", "in", B8, "store data, rb"),
    ("MRE", "in", None, "1 = drive D with the addressed byte"),
    ("MWE", "in", None, "1 = store at P2"),
    ("P2", "in", None, "write strobe"),
    ("D", "out", B8, "byte read while MRE = 1, otherwise 0 (shared bus)")),
    [("A, MRE", "D", 28, "address to stable data"),
     ("A, W, MWE", "write latch", 14, "setup before P2 rises"),
     ("P2", "write latch", 14, "falling P2 to closed latch; hold A, W, MWE that long")],
    ["No reset: contents survive RESET. The schematic ships with all bytes 0."])

DISPLAY = Module("display", "Decimal display", "south", (64, 40, 56), make_ports(
    "south",
    ("V", "in", B8, "value, ra"),
    ("OUTE", "in", None, "1 = take a new value at P2"),
    ("P2", "in", None, "write strobe"),
    ("RST", "in", None, "1 = clear to 0"), start=36),
    [("V, OUTE", "value latch", 6, "setup before P2 rises"),
     ("P2", "value latch", 6, "falling P2 to closed latch; hold V, OUTE that long"),
     ("P2", "lamps", 80, "rising P2 to the final digits")],
    ["Three 5x9 seven-segment digits of redstone lamps in the plane x = 0, read from the west.",
     "Hundreds at the north end. Leading zeros are dark, value 0 shows a single 0."])

REGFILE = Module("regfile", "Register file and write-back latch", "south", (96, 32, 56), make_ports(
    "south",
    ("RB", "in", range(3), "source register b, instruction bits 5..3"),
    ("RA", "in", range(3), "source register a, instruction bits 8..6"),
    ("RD", "in", range(3), "destination register, instruction bits 11..9"),
    ("RWE", "in", None, "1 = write rd at P2"),
    ("P1", "in", None, "open the write-back latch"),
    ("P2", "in", None, "write strobe"),
    ("RST", "in", None, "1 = clear r1..r7"),
    ("A", "out", B8, "value of register a"),
    ("B", "out", B8, "value of register b"),
    ("D", "in", B8, "result bus into the write-back latch")),
    [("RA, RB", "A, B", 20, "register number to stable value"),
     ("P2", "A, B", 24, "rising P2 to stable new values"),
     ("D", "write-back latch", 4, "setup before P1 rises"),
     ("P1", "write-back latch", 6, "falling P1 to closed latch; hold D that long"),
     ("P2", "registers", 14, "falling P2 to closed registers; hold RD, RWE that long"),
     ("RD, RWE", "write strobe gate", 10, "setup before P2 rises"),
     ("RST", "A, B", 40, "RST = 1 to all registers 0")],
    ["r0 has no storage: it reads 0 and writes to it are dropped.",
     "The write-back latch must be closed before P2 opens a register."])

ALU = Module("alu", "ALU and flags", "south", (96, 48, 56), make_ports(
    "south",
    ("A", "in", B8, "operand a"),
    ("B", "in", B8, "operand b"),
    *[(op, "in", None, f"1 = {op}") for op in ALU_OPS],
    ("P1", "in", None, "open the flag capture latch"),
    ("P2", "in", None, "open the flag latch if any operation is selected"),
    ("RST", "in", None, "1 = clear Z and C"),
    ("Z", "out", None, "zero flag of the last ALU instruction"),
    ("C", "out", None, "carry flag of the last ALU instruction"),
    ("D", "out", B8, "result, 0 if no operation is selected (shared bus)")),
    [("A, B, operation", "D", 48, "operands to stable result"),
     ("A, B, operation", "flag capture latch", 54, "setup before P1 rises"),
     ("P1", "flag capture latch", 6, "falling P1 to closed latch; hold operands that long"),
     ("P2", "flag latch", 6, "falling P2 to closed latch; hold the operation that long"),
     ("P2", "Z, C", 8, "rising P2 to stable flags"),
     ("RST", "Z, C", 24, "RST = 1 to Z = C = 0")],
    ["At most one operation input is 1.",
     "C is the carry out of ADD, NOT borrow for SUB, the bit shifted out for SHR, else 0."])

NORTH = [CLOCK, PC, ROM, DECODER, RAM]
SOUTH = [DISPLAY, REGFILE, ALU]
MODULES = {m.name: m for m in NORTH + SOUTH}


def budget(module, source, target):
    """Maximum delay in rt of one timing arc."""
    return next(a[2] for a in MODULES[module].arcs if a[0] == source and a[1] == target)


def _bus(name, src, dsts, bits, src_offset=0):
    """[(net, [driver], [sinks])] with (module, port) pairs; src/dst are (module, prefix)."""
    return [(f"{name}{i}", [(src[0], f"{src[1]}{i}")],
             [(m, f"{p}{i - off}") for m, p, off in dsts if i - off >= 0]) for i in bits]


def nets():
    out = []

    def one(name, src, *dsts):
        out.append((name, [src], list(dsts)))

    one("P1", ("clock", "P1"), ("pc", "P1"), ("regfile", "P1"), ("alu", "P1"))
    one("P2", ("clock", "P2"), ("display", "P2"), ("regfile", "P2"), ("alu", "P2"), ("ram", "P2"))
    one("P3", ("clock", "P3"), ("pc", "P3"))
    one("RST", ("clock", "RST"), ("pc", "RST"), ("display", "RST"), ("regfile", "RST"), ("alu", "RST"))
    one("HALT", ("decoder", "HALT"), ("clock", "HALT"))
    for s in ("JMP", "BZ", "BC"):
        one(s, ("decoder", s), ("pc", s))
    one("RWE", ("decoder", "RWE"), ("regfile", "RWE"))
    one("OUTE", ("decoder", "OUTE"), ("display", "OUTE"))
    one("MRE", ("decoder", "MRE"), ("ram", "MRE"))
    one("MWE", ("decoder", "MWE"), ("ram", "MWE"))
    for s in ALU_OPS:
        one(s, ("decoder", s), ("alu", s))
    one("Z", ("alu", "Z"), ("pc", "Z"))
    one("C", ("alu", "C"), ("pc", "C"))
    out += _bus("PC", ("pc", "PC"), [("rom", "A", 0)], B6)
    for i in range(16):
        dsts = []
        if i < 6:
            dsts.append(("pc", f"T{i}"))
        if i < 8 or i >= 12:
            dsts.append(("decoder", f"I{i}"))
        for reg, lsb in (("RB", 3), ("RA", 6), ("RD", 9)):
            if lsb <= i < lsb + 3:
                dsts.append(("regfile", f"{reg}{i - lsb}"))
        out.append((f"I{i}", [("rom", f"I{i}")], dsts))
    for i in B8:
        out.append((f"A{i}", [("regfile", f"A{i}")], [("alu", f"A{i}"), ("display", f"V{i}")]
                    + ([("ram", f"A{i}")] if i < 5 else [])))
        out.append((f"B{i}", [("regfile", f"B{i}")], [("alu", f"B{i}"), ("ram", f"W{i}")]))
        out.append((f"D{i}", [("alu", f"D{i}"), ("ram", f"D{i}"), ("decoder", f"D{i}")],
                    [("regfile", f"D{i}")]))
    return out
