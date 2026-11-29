"""Load the 32-bit MCU ELF and interpret its GNU-disassembled instructions."""
import ctypes as C
import hashlib
import json
from pathlib import Path
import re
import struct

FLASH_BASE = 0x00100000
FLASH_SIZE = 32768
RAM_BASE = 0x00200000
RAM_SIZE = 8192
MASK32 = 0xFFFFFFFF

OPCODES = {name: i for i, name in enumerate((
    "mov movzx movsx lea push pop call ret jmp jcc setcc "
    "add adc sub sbb cmp inc dec and or xor test not neg shl shr sar imul "
    "bt nop xchg leave hlt rol"
).split())}
CONDITIONS = dict(zip("a ae b be e ne g ge l le s ns o no p np".split(), range(16)))
ALIASES = {
    "nbe": "a", "nb": "ae", "nc": "ae", "nae": "b", "c": "b", "na": "be",
    "z": "e", "nz": "ne", "nle": "g", "nl": "ge", "nge": "l", "ng": "le",
    "pe": "p", "po": "np",
}
REGISTER_NAMES = [
    ("eax", "ax", "al", "ah"), ("ecx", "cx", "cl", "ch"),
    ("edx", "dx", "dl", "dh"), ("ebx", "bx", "bl", "bh"),
    ("esp", "sp"), ("ebp", "bp"), ("esi", "si"), ("edi", "di"),
]
REGISTERS = {
    name: (i, (4, 2, 1, 1)[j], 8 if j == 3 else 0)
    for i, pair in enumerate(REGISTER_NAMES)
    for j, name in enumerate(pair)
}
WIDTH_PREFIXES = {"byte": 1, "word": 2, "dword": 4}
INSTRUCTION_LINE = re.compile(r"^\s*([\da-f]+):\s*([a-z][a-z\d]*)\s*(.*?)\s*$")
RAW_LINE = re.compile(r"^\s*([\da-f]+):\t([0-9a-f ]+)\t(.+)$")
MEMORY_WIDTH = re.compile(r"^(byte|word|dword) ptr ", re.IGNORECASE)


class Operand(C.Structure):
    _fields_ = [
        ("kind", C.c_int32), ("width", C.c_int32), ("reg", C.c_int32),
        ("shift", C.c_int32), ("base", C.c_int32), ("index", C.c_int32),
        ("scale", C.c_int32), ("value", C.c_uint32),
    ]


class Instruction(C.Structure):
    _fields_ = [
        ("pc", C.c_uint32), ("next", C.c_uint32),
        ("op", C.c_int32), ("condition", C.c_int32),
        ("a", Operand), ("b", Operand), ("c", Operand),
    ]


class Cpu(C.Structure):
    _fields_ = [
        ("registers", C.c_uint32 * 8), ("pc", C.c_uint32),
        ("flags", C.c_uint32), ("ram_floor", C.c_uint32), ("executed", C.c_uint64),
        ("interrupt_at", C.c_uint64),
    ]


READ = C.CFUNCTYPE(C.c_int, C.c_uint32, C.c_uint32, C.POINTER(C.c_uint32))
WRITE = C.CFUNCTYPE(C.c_int, C.c_uint32, C.c_uint32, C.c_uint32)


def parse_operand(text, direct_target=False):
    if direct_target:
        return Operand(kind=2, width=4, value=int(text.split()[0], 16))

    text = text.lower()
    if text in REGISTERS:
        register, width, shift = REGISTERS[text]
        return Operand(kind=1, width=width, reg=register, shift=shift)

    width = 0
    match = MEMORY_WIDTH.match(text)
    if match:
        width = WIDTH_PREFIXES[match[1]]
        text = text[match.end():]
    if ":" in text or text.startswith("["):
        expression = text.split(":")[-1].strip("[]")
        base = index = -1
        scale = 1
        offset = 0
        for term in re.findall(r"[+-]?[^+-]+", expression.replace(" ", "")):
            name = term.lstrip("+")
            if "*" in name:
                register, stride = name.split("*")
                index = REGISTERS[register][0]
                scale = int(stride)
            elif name in REGISTERS:
                if base >= 0:
                    index = REGISTERS[name][0]
                else:
                    base = REGISTERS[name][0]
            else:
                offset += int(name, 0)
        return Operand(kind=3, width=width, base=base, index=index,
                       scale=scale, value=offset & MASK32)
    return Operand(kind=2, width=0, value=int(text, 0) & MASK32)


def decode(assembly, flash=None):
    rows = []
    for line in assembly.splitlines():
        next_pc = 0
        raw = RAW_LINE.match(line)
        if raw:
            address = int(raw[1], 16)
            encoded = bytes.fromhex(raw[2])
            next_pc = address + len(encoded)
            offset = address - FLASH_BASE
            if flash is not None and (
                offset < 0 or flash[offset:offset + len(encoded)] != encoded
            ):
                raise ValueError(f"Decoded instruction bytes differ from ELF at {address:#x}")
            line = f"{raw[1]}: {raw[3]}"
        match = INSTRUCTION_LINE.match(line)
        if not match:
            continue
        address = int(match[1], 16)
        opcode = match[2]
        operands = match[3].split("#", maxsplit=1)[0].strip()
        code = -1
        if opcode.startswith("j") and opcode != "jmp":
            suffix = opcode[1:]
            code = CONDITIONS[ALIASES.get(suffix, suffix)]
            opcode = "jcc"
        if opcode.startswith("set"):
            suffix = opcode[3:]
            code = CONDITIONS[ALIASES.get(suffix, suffix)]
            opcode = "setcc"
        if opcode == "sal":
            opcode = "shl"
        if opcode not in OPCODES:
            raise ValueError(f"Unsupported MCU instruction at {address:#x}: {match[2]}")
        args = [parse_operand(part.strip(), opcode in {"call", "jmp", "jcc"})
                for part in operands.split(",")] if operands else []
        if len(args) > 3:
            raise ValueError(f"Too many operands at {address:#x}")
        width = next((arg.width for arg in args if arg.width), 4)
        for arg in args:
            if arg.width == 0:
                arg.width = width
        args += [Operand()] * (3 - len(args))
        if opcode == "imul" and args[1].kind == 0:
            raise ValueError(f"One-operand IMUL is unsupported at {address:#x}")
        if opcode == "bt" and args[0].kind != 1:
            raise ValueError(f"Memory BT is unsupported at {address:#x}")
        if flash is not None and not raw:
            raise ValueError(f"Missing instruction bytes at {address:#x}")
        rows.append(Instruction(address, next_pc, OPCODES[opcode], code, *args))

    if not rows:
        raise ValueError("The disassembly contains no instructions")
    if any(left.pc >= right.pc for left, right in zip(rows, rows[1:])):
        raise ValueError("The disassembly is not a linear text section")
    for ins, next_ins in zip(rows, rows[1:]):
        if not ins.next:
            ins.next = next_ins.pc
        elif ins.next > next_ins.pc:
            raise ValueError(f"Overlapping decoded instructions at {ins.pc:#x}")
    return (Instruction * len(rows))(*rows)


def load_elf(path):
    elf = path.read_bytes()
    if len(elf) < 52 or elf[:6] != b"\x7fELF\x01\x01":
        raise ValueError("Expected a little-endian 32-bit ELF image")
    kind, machine, _, entry, phoff = struct.unpack_from("<HHIII", elf, 16)
    phsize, phnum = struct.unpack_from("<HH", elf, 42)
    if kind != 2 or machine != 6 or phsize != 32:
        raise ValueError("Expected an executable for the Intel MCU ABI")
    if phoff + phsize * phnum > len(elf):
        raise ValueError("ELF program header is truncated")

    flash = bytearray(FLASH_SIZE)
    ram = bytearray(RAM_SIZE)
    for i in range(phnum):
        segment, offset, address, _, size, memsize, _, _ = struct.unpack_from(
            "<8I", elf, phoff + i * phsize
        )
        if segment != 1 or memsize == 0:
            continue
        if offset + size > len(elf) or memsize < size:
            raise ValueError("ELF load segment is truncated")
        for base, memory in ((FLASH_BASE, flash), (RAM_BASE, ram)):
            start = max(base, address)
            stop = min(base + len(memory), address + size)
            if start < stop:
                memory[start - base:stop - base] = elf[
                    offset + start - address:offset + stop - address
                ]
    return entry, bytes(flash), bytes(ram)


class MCU:
    """Reuse immutable firmware and start each boot with clean CPU state and SRAM."""

    def __init__(self, build_directory):
        directory = Path(build_directory)
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        elf = directory / "firmware.elf"
        disassembly = directory / "firmware.disasm"
        for path, key in ((elf, "elf_sha256"), (disassembly, "disassembly_sha256")):
            if hashlib.sha256(path.read_bytes()).hexdigest() != manifest[key]:
                raise ValueError(f"Firmware build manifest mismatch for {path.name}")

        self.entry, flash, self.ram_initial = load_elf(elf)
        self.flash = (C.c_uint8 * FLASH_SIZE).from_buffer_copy(flash)
        self.instructions = decode(disassembly.read_text(encoding="utf-8"), flash)
        self.index = (C.c_int32 * FLASH_SIZE)(*([-1] * FLASH_SIZE))
        for i, ins in enumerate(self.instructions):
            position = ins.pc - FLASH_BASE
            if not 0 <= position < FLASH_SIZE:
                raise ValueError(f"Instruction address {ins.pc:#x} outside the model")
            self.index[position] = i

        library = C.CDLL(str((directory / "libmcu.so").resolve()))
        self.run = library.mcu_run
        self.run.argtypes = (
            C.POINTER(Cpu), C.POINTER(Instruction), C.POINTER(C.c_int32),
            C.POINTER(C.c_uint8), C.POINTER(C.c_uint8), C.c_uint64, READ, WRITE,
        )
        self.run.restype = C.c_int

    def boot(self, board, budget=500_000):
        state = Cpu(pc=self.entry, ram_floor=RAM_BASE + RAM_SIZE)
        ram = (C.c_uint8 * RAM_SIZE).from_buffer_copy(self.ram_initial)
        error = None

        def read(address, width, output):
            nonlocal error
            try:
                output[0] = board.read(address, width)
                return 0
            except Exception as caught:
                error = caught
                return getattr(caught, "bus_code", 2)

        def write(address, width, value):
            nonlocal error
            try:
                board.write(address, width, value)
                return 0
            except Exception as caught:
                error = caught
                return getattr(caught, "bus_code", 2)

        board.cpu = state
        code = self.run(state, self.instructions, self.index, ram, self.flash,
                        budget, READ(read), WRITE(write))
        if error is not None and code != 1:
            raise RuntimeError(f"MCU bus error near {state.pc:#x}") from error
        if code not in (0, 1):
            raise RuntimeError(f"MCU exit {code} near {state.pc:#x}")
        return code, state.executed, RAM_BASE + RAM_SIZE - state.ram_floor
