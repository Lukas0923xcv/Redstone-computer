"""Instruction set of the game computer: that of rsc without OUT, plus pixels, keys and two branches."""

# name: (opcode, function bits, operand kinds in assembly order)
OPS = {
    "NOP": (0, 0, ()),
    "ADD": (1, 0, ("rd", "ra", "rb")),
    "SUB": (2, 0, ("rd", "ra", "rb")),
    "AND": (3, 0, ("rd", "ra", "rb")),
    "OR": (4, 0, ("rd", "ra", "rb")),
    "XOR": (5, 0, ("rd", "ra", "rb")),
    "SHR": (6, 0, ("rd", "ra")),
    "LDI": (7, 0, ("rd", "imm")),
    "LD": (8, 0, ("rd", "mem")),
    "IN": (8, 1, ("rd",)),
    "ST": (9, 0, ("mem", "rb")),
    "TEST": (10, 0, ("ra", "rb")),
    "PLOT": (10, 1, ("ra", "rb")),
    "ERASE": (10, 2, ("ra", "rb")),
    "MOVE": (10, 3, ("rd", "ra", "rb")),
    "JMP": (11, 0, ("target",)),
    "JK": (11, 256, ("target",)),
    "BZ": (12, 0, ("target",)),
    "BC": (13, 0, ("target",)),
    "HLT": (14, 0, ()),
    "BN": (15, 0, ("target",)),
}
HAS_FUNCTION = {8: 1, 10: 3, 11: 256}   # opcode: mask of the function bits it looks at
NAMES = {(code, fn): name for name, (code, fn, _) in OPS.items()}
# kind: (lowest bit, width). "mem" is an address register and shares ra's field.
FIELDS = {"rd": (9, 3), "ra": (6, 3), "mem": (6, 3), "rb": (3, 3), "imm": (0, 8), "target": (0, 7)}
ALU = ("ADD", "SUB", "AND", "OR", "XOR", "SHR")
PIXEL = ("TEST", "PLOT", "ERASE", "MOVE")
FLAGS = ALU + PIXEL                       # instructions that change Z and C
WRITES_RD = ALU + PIXEL + ("LDI", "LD", "IN")
ROM_WORDS, RAM_BYTES, REGISTERS, KEYS = 128, 32, 8, 4


# Bits an instruction does not look at. TEST, PLOT and ERASE write rd, so theirs must stay 0.
FREE = {"SHR": 0x3F, "LD": 0x3E, "IN": 0x1FE, "ST": 0xE07, "HLT": 0xFFF,
        **dict.fromkeys(("ADD", "SUB", "AND", "OR", "XOR"), 7), **dict.fromkeys(PIXEL, 4),
        **dict.fromkeys(("JMP", "JK", "BZ", "BC", "BN"), 0xE80)}


def quiet(words):
    """Free bits copied from the word before: fewer lines switch, less work for the server."""
    out = []
    for w in words:
        free = FREE.get(fields(w)[0], 0)
        out.append(w & ~free | out[-1] & free if out else w)
    return out


def encode(name, *operands):
    code, fn, kinds = OPS[name]
    if len(operands) != len(kinds):
        raise ValueError(f"{name} takes {len(kinds)} operands, got {len(operands)}")
    word = code << 12 | fn
    for kind, value in zip(kinds, operands):
        low, width = FIELDS[kind]
        if not 0 <= value < 1 << width:
            raise ValueError(f"{name}: {kind} = {value} does not fit in {width} bits")
        word |= value << low
    if name == "JK" and word & 24:
        raise ValueError("JK: bits 3 and 4 of the target must be 0, the key number goes there")
    return word


def fields(word):
    """(name, rd, ra, rb) of any word; what a field means depends on the name."""
    code = word >> 12
    return NAMES[code, word & HAS_FUNCTION.get(code, 0)], word >> 9 & 7, word >> 6 & 7, word >> 3 & 7


def decode(word):
    """(name, operands in assembly order)"""
    name = fields(word)[0]
    return name, tuple(word >> FIELDS[k][0] & (1 << FIELDS[k][1]) - 1 for k in OPS[name][2])


def disassemble(word):
    name, values = decode(word)
    form = {"imm": "{}", "target": "{}", "mem": "[r{}]"}
    return " ".join([name, ", ".join(form.get(k, "r{}").format(v)
                                     for k, v in zip(OPS[name][2], values))]).strip()
