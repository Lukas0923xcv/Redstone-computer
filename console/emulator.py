"""Reference emulator of the game computer. The build is compared with this.

    python -m console.emulator console/programs/pong.asm           watch it in the terminal
        Keys: w and s for K0 and K1, i and k for K2 and K3, q to leave.
    python -m console.emulator prog.asm --max 500 --trace     print every instruction instead

RAM is the screen. Pixel (x, y), counted from the top left, is bit x mod 8 of byte
2 * y + x // 8. Pixel instructions address it with one byte, 16 * y + x.
"""
import argparse
import sys
from dataclasses import dataclass, field

from rsc.assembler import assemble

from . import isa


@dataclass
class Machine:
    rom: list
    regs: list = field(default_factory=lambda: [0] * isa.REGISTERS)
    ram: list = field(default_factory=lambda: [0] * isa.RAM_BYTES)
    pc: int = 0
    z: int = 0
    c: int = 0
    keys: int = 0       # latched presses, cleared by IN and JK
    halted: bool = False

    def __post_init__(self):
        if len(self.rom) > isa.ROM_WORDS:
            raise ValueError(f"program has {len(self.rom)} words, ROM holds {isa.ROM_WORDS}")
        self.rom = list(self.rom) + [0] * (isa.ROM_WORDS - len(self.rom))

    def reset(self):
        """RESET button: everything goes to 0, the screen too."""
        self.__init__(self.rom)

    def press(self, key):
        self.keys |= 1 << key

    def pixel(self, p):
        return self.ram[p >> 3] >> (p & 7) & 1

    def set_pixel(self, p, on):
        self.ram[p >> 3] = self.ram[p >> 3] & ~(1 << (p & 7)) | on << (p & 7)

    def step(self):
        """One clock cycle. HLT leaves the PC on itself."""
        if self.halted:
            return
        word = self.rom[self.pc]
        name, rd, ra, rb = isa.fields(word)
        r, following = self.regs, (self.pc + 1) % isa.ROM_WORDS
        a, b = r[ra], r[rb]
        if name in isa.ALU:
            result, carry = {
                "ADD": (a + b, a + b > 255),
                "SUB": (a - b, a >= b),
                "AND": (a & b, 0),
                "OR": (a | b, 0),
                "XOR": (a ^ b, 0),
                "SHR": (a >> 1, a & 1),
            }[name]
            self.write(rd, result & 255)
            self.z, self.c = int(result & 255 == 0), int(carry)
        elif name in isa.PIXEL:
            new = a + b & 255
            hit = self.pixel(new)
            self.z, self.c = int(new == 0), hit
            if name == "ERASE":
                self.set_pixel(new, 0)
            elif name != "TEST" and not hit:
                self.set_pixel(new, 1)
                if name == "MOVE":
                    self.set_pixel(a, 0)
                    self.write(rd, new)
        elif name == "LDI":
            self.write(rd, word & 255)
        elif name == "LD":
            self.write(rd, self.ram[(a >> 1) % isa.RAM_BYTES])
        elif name == "IN":
            self.write(rd, self.keys)
            self.keys = 0
        elif name == "ST":
            self.ram[(a >> 1) % isa.RAM_BYTES] = b
        elif name == "JK":
            if self.keys:
                k = min(k for k in range(isa.KEYS) if self.keys >> k & 1)
                self.keys &= ~(1 << k)
                following = (word & 127) + 8 * k & 127
        elif name == "HLT":
            self.halted = True
            return
        elif (name == "JMP" or name == "BZ" and self.z or name == "BC" and self.c
              or name == "BN" and not self.c and not self.keys):
            following = word & 127
        self.pc = following

    def write(self, rd, value):
        if rd:
            self.regs[rd] = value

    def picture(self, on="##", off=" ."):
        return "\n".join("".join(on if self.pixel(16 * y + x) else off for x in range(16))
                         for y in range(16))


def play(m, rate):
    """Terminal version at `rate` instructions per second."""
    import select
    import termios
    import time
    import tty
    old = termios.tcgetattr(sys.stdin)
    tty.setcbreak(sys.stdin)
    print("\x1b[2J")
    try:
        while not m.halted:
            while select.select([sys.stdin], [], [], 0)[0]:
                key = sys.stdin.read(1)
                if key == "q":
                    return
                if key in "wsik":
                    m.press("wsik".index(key))
            m.step()
            print("\x1b[H" + m.picture("██", "  "))
            time.sleep(1 / rate)
    finally:
        termios.tcsetattr(sys.stdin, termios.TCSADRAIN, old)


def main():
    ap = argparse.ArgumentParser(description="Run a program in the emulator.")
    ap.add_argument("source")
    ap.add_argument("--trace", action="store_true")
    ap.add_argument("--max", type=int, default=2000)
    ap.add_argument("--rate", type=float, default=20, help="instructions per second when playing")
    a = ap.parse_args()
    with open(a.source) as f:
        m = Machine(assemble(f.read(), isa))
    if not a.trace:
        return play(m, a.rate)
    for n in range(1, a.max + 1):
        pc = m.pc
        m.step()
        print(f"{n:5} {pc:03} {isa.disassemble(m.rom[pc]):18} "
              f"r={' '.join(f'{x:3}' for x in m.regs)} Z={m.z} C={m.c}")
        if m.halted:
            break
    print(m.picture())


if __name__ == "__main__":
    main()
