"""Instruction set: opcodes, field positions, encode and decode."""

# name: (opcode, operand kinds in assembly order)
OPS = {
    "NOP": (0, ()),
    "ADD": (1, ("rd", "ra", "rb")),
    "SUB": (2, ("rd", "ra", "rb")),
    "AND": (3, ("rd", "ra", "rb")),
    "OR": (4, ("rd", "ra", "rb")),
    "XOR": (5, ("rd", "ra", "rb")),
    "SHR": (6, ("rd", "ra")),
    "LDI": (7, ("rd", "imm")),
    "LD": (8, ("rd", "mem")),
    "ST": (9, ("mem", "rb")),
    "OUT": (10, ("ra",)),
    "JMP": (11, ("target",)),
    "BZ": (12, ("target",)),
    "BC": (13, ("target",)),
    "HLT": (14, ()),
}
NAMES = {code: name for name, (code, _) in OPS.items()}
# kind: (lowest bit, width). "mem" is an address register and shares ra's field.
FIELDS = {"rd": (9, 3), "ra": (6, 3), "mem": (6, 3), "rb": (3, 3), "imm": (0, 8), "target": (0, 6)}
ALU = ("ADD", "SUB", "AND", "OR", "XOR", "SHR")
WRITES_RD = ALU + ("LDI", "LD")
ROM_WORDS, RAM_BYTES, REGISTERS = 64, 32, 8


def encode(name, *operands):
    code, kinds = OPS[name]
    if len(operands) != len(kinds):
        raise ValueError(f"{name} takes {len(kinds)} operands, got {len(operands)}")
    word = code << 12
    for kind, value in zip(kinds, operands):
        low, width = FIELDS[kind]
        if not 0 <= value < 1 << width:
            raise ValueError(f"{name}: {kind} = {value} does not fit in {width} bits")
        word |= value << low
    return word


def decode(word):
    """(name, operands). Opcode 15 is reserved and decodes as NOP."""
    name = NAMES.get(word >> 12, "NOP")
    return name, tuple(word >> FIELDS[k][0] & (1 << FIELDS[k][1]) - 1 for k in OPS[name][1])


def disassemble(word):
    name, values = decode(word)
    form = {"imm": "{}", "target": "{}", "mem": "[r{}]"}
    return " ".join([name, ", ".join(form.get(k, "r{}").format(v)
                                     for k, v in zip(OPS[name][1], values))]).strip()
