.section .text.init, "ax", @progbits
.global _start
.type _start, @function
_start:
    movl $0x00202000, %esp
    call firmware_entry
    hlt
.size _start, . - _start

.section .note.GNU-stack, "", @progbits
