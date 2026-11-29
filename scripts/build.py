#!/usr/bin/env python3
"""Build the freestanding MCU image and the host ISA simulator."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BUILD = ROOT / "build"
FIRMWARE_FLAGS = [
    "-std=c11", "-m32", "-miamcu", "-march=i386", "-Wa,-march=iamcu", "-Os",
    "-ffreestanding", "-fno-builtin", "-fno-pic", "-fno-pie",
    "-fno-stack-protector", "-fno-jump-tables", "-fno-unwind-tables",
    "-fno-asynchronous-unwind-tables", "-fstack-usage",
    "-Wall", "-Wextra", "-Werror",
]


def command(args, **kwargs):
    return subprocess.run(args, cwd=ROOT, check=True, text=True, **kwargs)


def first_line(binary):
    return command([binary, "--version"], capture_output=True).stdout.splitlines()[0]


def build(destination=DEFAULT_BUILD):
    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    gcc = os.environ.get("GCC", "gcc")
    linker = os.environ.get("LD", "ld")
    objdump = os.environ.get("OBJDUMP", "objdump")

    objects = []
    for source in ("planner.c", "main.c", "start.S"):
        target = destination / (Path(source).stem + ".o")
        flags = (FIRMWARE_FLAGS if source.endswith(".c") else
                 ["-m32", "-miamcu", "-Wa,-march=iamcu"])
        command([gcc, *flags, "-c", f"firmware/{source}", "-o", str(target)])
        objects.append(str(target))

    image = destination / "firmware.elf"
    command([linker, "-m", "elf_iamcu", "--fatal-warnings", "-T",
             "firmware/iamcu.ld", "-Map", str(destination / "firmware.map"),
             "-o", str(image), *objects])
    assembly = command([objdump, "-dwz", "-Mintel", str(image)],
                       capture_output=True).stdout
    # objdump prints the ELF's path in its banner. Use a name that travels.
    disassembly = destination / "firmware.disasm"
    disassembly.write_text(assembly.replace(str(image), image.name), encoding="utf-8")

    simulator = destination / "libmcu.so"
    command([gcc, "-std=c11", "-O2", "-fPIC", "-shared", "-Wall", "-Wextra",
             "-Werror", "sim/cpu.c", "-o", str(simulator)])
    manifest = {
        "firmware_compiler": first_line(gcc),
        "linker": first_line(linker),
        "objdump": first_line(objdump),
        "elf_sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
        "disassembly_sha256": hashlib.sha256(disassembly.read_bytes()).hexdigest(),
    }
    (destination / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_BUILD)
    args = parser.parse_args()
    print(f"Built MCU image and simulator in {build(args.out)}")


if __name__ == "__main__":
    main()
