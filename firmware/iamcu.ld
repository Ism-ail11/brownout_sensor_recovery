ENTRY(_start)

MEMORY {
    flash (rx)  : ORIGIN = 0x00100000, LENGTH = 32K
    ram   (rw)  : ORIGIN = 0x00200000, LENGTH = 8K
}

SECTIONS {
    .text : { *(.text.init) *(.text .text.*) } > flash
    .rodata : { *(.rodata .rodata.*) } > flash
    .data : { *(.data .data.*) } > ram
    .bss (NOLOAD) : { *(.bss .bss.*) *(COMMON) } > ram
    /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) }
}
