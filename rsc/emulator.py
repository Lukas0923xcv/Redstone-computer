"""Reference emulator. The redstone build is compared with this after every instruction.

    python -m rsc.emulator programs/fibonacci.asm [--trace] [--max N]
"""
import argparse
from dataclasses import dataclass, field

from . import isa


@dataclass
class Machine:
    rom: list
    regs: list = field(default_factory=lambda: [0] * isa.REGISTERS)
    ram: list = field(default_factory=lambda: [0] * isa.RAM_BYTES)
    pc: int = 0
    z: int = 0
    c: int = 0
    display: int = 0
    halted: bool = False
    outputs: list = field(default_factory=list)  # every value OUT has shown, for tests

    def __post_init__(self):
        if len(self.rom) > isa.ROM_WORDS:
            raise ValueError(f"program has {len(self.rom)} words, ROM holds {isa.ROM_WORDS}")
        self.rom = list(self.rom) + [0] * (isa.ROM_WORDS - len(self.rom))

    def reset(self):
        """RESET button: everything except RAM goes to 0."""
        self.regs = [0] * isa.REGISTERS
        self.pc = self.z = self.c = self.display = 0
        self.halted = False

    def step(self):
        """One clock cycle. HLT leaves the PC on itself."""
        if self.halted:
            return
        name, v = isa.decode(self.rom[self.pc])
        r, following = self.regs, (self.pc + 1) % isa.ROM_WORDS
        if name in isa.ALU:
            a = r[v[1]]
            b = r[v[2]] if len(v) > 2 else 0
            result, carry = {
                "ADD": (a + b, a + b > 255),
                "SUB": (a - b, a >= b),
                "AND": (a & b, 0),
                "OR": (a | b, 0),
                "XOR": (a ^ b, 0),
                "SHR": (a >> 1, a & 1),
            }[name]
            self.write(v[0], result & 255)
            self.z, self.c = int(result & 255 == 0), int(carry)
        elif name == "LDI":
            self.write(*v)
        elif name == "LD":
            self.write(v[0], self.ram[r[v[1]] % isa.RAM_BYTES])
        elif name == "ST":
            self.ram[r[v[0]] % isa.RAM_BYTES] = r[v[1]]
        elif name == "OUT":
            self.display = r[v[0]]
            self.outputs.append(self.display)
        elif name == "HLT":
            self.halted = True
            return
        elif name == "JMP" or name == "BZ" and self.z or name == "BC" and self.c:
            following = v[0]
        self.pc = following

    def write(self, rd, value):
        if rd:
            self.regs[rd] = value

    def run(self, max_steps=100_000):
        """Run to HLT; returns the number of instructions including HLT."""
        for n in range(1, max_steps + 1):
            self.step()
            if self.halted:
                return n
        raise RuntimeError(f"no HLT within {max_steps} instructions")

    def state(self):
        return (self.pc, tuple(self.regs), self.z, self.c, tuple(self.ram), self.display)


def main():
    from .assembler import assemble
    ap = argparse.ArgumentParser(description="Run a program in the emulator.")
    ap.add_argument("source")
    ap.add_argument("--trace", action="store_true")
    ap.add_argument("--max", type=int, default=100_000)
    a = ap.parse_args()
    m = Machine(assemble(open(a.source).read()))
    n = 0
    while not m.halted and n < a.max:
        pc = m.pc
        m.step()
        n += 1
        if a.trace:
            print(f"{n:5} {pc:02} {isa.disassemble(m.rom[pc]):18} "
                  f"r={' '.join(f'{x:3}' for x in m.regs)} Z={m.z} C={m.c} out={m.display}")
    print(f"{'halted' if m.halted else 'stopped'} after {n} instructions, display history {m.outputs}")


if __name__ == "__main__":
    main()
