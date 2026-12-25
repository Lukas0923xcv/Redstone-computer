"""Random programs for the comparison of the build with the emulator."""
import random

from . import isa

KINDS = [*isa.ALU, *isa.PIXEL, *isa.PIXEL, "MOVE", "MOVE", "LDI", "LDI", "LDI", "LD", "ST", "ST", "IN", "NOP",
         "JMP", "JK", "BZ", "BC", "BN"]


def program(seed, kinds=KINDS):
    """128 words: eight instructions that load the registers, then anything but HLT, with
    random bits where an instruction looks at none. Branches lead
    a few words on, so that the program does not get caught in a short loop."""
    rnd = random.Random(seed)
    words = [isa.encode("LDI", r, rnd.randrange(256)) for r in range(8)]
    while len(words) < isa.ROM_WORDS:
        name = rnd.choice(kinds)
        ahead = len(words) + rnd.randint(1, 6)
        if name == "JK":
            ahead &= 0b1100111
        words.append(isa.encode(name, *(
            ahead % isa.ROM_WORDS if kind == "target" else rnd.randrange(1 << isa.FIELDS[kind][1])
            for kind in isa.OPS[name][2])) | rnd.randrange(1 << 12) & isa.FREE.get(name, 0))
    return words
