/* Instruction semantics for the freestanding project's i386/IAMCU subset. */
#include <stdint.h>

#define FLASH_BASE 0x00100000u
#define FLASH_SIZE 32768u
#define RAM_BASE 0x00200000u
#define RAM_SIZE 8192u
#define STACK 4

enum Kind { NONE, REG, IMM, MEM };
enum Op {
    MOV, MOVZX, MOVSX, LEA, PUSH, POP, CALL, RET, JMP, JCC, SETCC,
    ADD, ADC, SUB, SBB, CMP, INC, DEC, AND, OR, XOR, TEST, NOT, NEG,
    SHL, SHR, SAR, IMUL, BT, NOP, XCHG, LEAVE, HLT, ROL
};
enum Condition { A, AE, B, BE, E, NE, G, GE, L, LE, S, NS, O, NO, P, NP };
enum Flag { CF = 1u, ZF = 2u, SF = 4u, OF = 8u, PF = 16u };

typedef struct {
    int32_t kind, width, reg, shift, base, index, scale;
    uint32_t value;
} Operand;

typedef struct {
    uint32_t pc, next;
    int32_t op, condition;
    Operand a, b, c;
} Instruction;

typedef struct {
    uint32_t reg[8], pc, flags, ram_floor;
    uint64_t executed, interrupt_at;
} Cpu;

typedef int (*BusRead)(uint32_t address, uint32_t width, uint32_t *value);
typedef int (*BusWrite)(uint32_t address, uint32_t width, uint32_t value);

typedef struct {
    Cpu *cpu;
    uint8_t *ram;
    const uint8_t *flash;
    BusRead read;
    BusWrite write;
    int fault;
} Bus;

static uint32_t mask(int width)
{
    return width == 4 ? UINT32_MAX : (1u << (8 * width)) - 1u;
}

static uint32_t sign_bit(int width)
{
    return 1u << (8 * width - 1);
}

static int32_t signed_value(uint32_t value, int width)
{
    uint32_t sign = sign_bit(width);
    uint32_t narrowed = value & mask(width);
    return (int32_t)((narrowed ^ sign) - sign);
}

static uint32_t load_bytes(const uint8_t *source, int width)
{
    uint32_t value = 0;
    for (int i = 0; i < width; ++i) {
        value |= (uint32_t)source[i] << (8 * i);
    }
    return value;
}

static void note_ram(Cpu *cpu, uint32_t address)
{
    if (address < cpu->ram_floor) {
        cpu->ram_floor = address;
    }
}

static uint32_t read_bus(Bus *bus, uint32_t address, int width)
{
    if (bus->fault) {
        return 0;
    }
    if (address >= RAM_BASE && address - RAM_BASE <= RAM_SIZE - (uint32_t)width) {
        note_ram(bus->cpu, address);
        return load_bytes(bus->ram + address - RAM_BASE, width);
    }
    if (address >= FLASH_BASE && address - FLASH_BASE <= FLASH_SIZE - (uint32_t)width) {
        return load_bytes(bus->flash + address - FLASH_BASE, width);
    }
    uint32_t value = 0;
    bus->fault = bus->read(address, (uint32_t)width, &value);
    return value;
}

static void write_bus(Bus *bus, uint32_t address, int width, uint32_t value)
{
    if (bus->fault) {
        return;
    }
    if (address >= RAM_BASE && address - RAM_BASE <= RAM_SIZE - (uint32_t)width) {
        note_ram(bus->cpu, address);
        uint8_t *destination = bus->ram + address - RAM_BASE;
        for (int i = 0; i < width; ++i) {
            destination[i] = (uint8_t)(value >> (8 * i));
        }
        return;
    }
    bus->fault = bus->write(address, (uint32_t)width, value & mask(width));
}

static uint32_t address_of(const Cpu *cpu, const Operand *operand)
{
    uint32_t result = operand->value;
    if (operand->base >= 0) {
        result += cpu->reg[operand->base];
    }
    if (operand->index >= 0) {
        result += cpu->reg[operand->index] * (uint32_t)operand->scale;
    }
    return result;
}

static uint32_t read_operand(Bus *bus, const Operand *operand)
{
    if (operand->kind == REG) {
        return (bus->cpu->reg[operand->reg] >> operand->shift) & mask(operand->width);
    }
    if (operand->kind == IMM) {
        return operand->value;
    }
    if (operand->kind == MEM) {
        return read_bus(bus, address_of(bus->cpu, operand), operand->width);
    }
    bus->fault = 2;
    return 0;
}

static void write_operand(Bus *bus, const Operand *operand, uint32_t value)
{
    if (operand->kind == REG && !bus->fault) {
        uint32_t field = mask(operand->width) << operand->shift;
        uint32_t *reg = &bus->cpu->reg[operand->reg];
        *reg = (*reg & ~field) | ((value << operand->shift) & field);
    } else if (operand->kind == MEM) {
        write_bus(bus, address_of(bus->cpu, operand), operand->width, value);
    }
}

static void push(Bus *bus, uint32_t value)
{
    uint32_t *sp = &bus->cpu->reg[STACK];
    *sp -= 4;
    write_bus(bus, *sp, 4, value);
}

static uint32_t pop(Bus *bus)
{
    uint32_t *sp = &bus->cpu->reg[STACK];
    uint32_t value = read_bus(bus, *sp, 4);
    *sp += 4;
    return value;
}

static uint32_t basic_flags(uint32_t value, int width)
{
    value &= mask(width);
    uint32_t low = value & 0xffu;
    low = (low ^ (low >> 4)) & 0xfu;
    return (value == 0 ? ZF : 0u) |
           (value & sign_bit(width) ? SF : 0u) |
           (((0x9669u >> low) & 1u) ? PF : 0u);
}

static int condition(uint32_t flags, int code)
{
    int carry = !!(flags & CF);
    int zero = !!(flags & ZF);
    int sign = !!(flags & SF);
    int overflow = !!(flags & OF);

    switch (code) {
    case A: return !carry && !zero;
    case AE: return !carry;
    case B: return carry;
    case BE: return carry || zero;
    case E: return zero;
    case NE: return !zero;
    case G: return !zero && sign == overflow;
    case GE: return sign == overflow;
    case L: return sign != overflow;
    case LE: return zero || sign != overflow;
    case S: return sign;
    case NS: return !sign;
    case O: return overflow;
    case NO: return !overflow;
    case P: return !!(flags & PF);
    case NP: return !(flags & PF);
    default: return 0;
    }
}

static uint32_t arithmetic(Cpu *cpu, int op, uint32_t left, uint32_t right, int width)
{
    uint32_t previous_carry = cpu->flags & CF;
    uint32_t bound = mask(width);
    left &= bound;
    right &= bound;
    uint32_t result;
    int carry;
    int overflow;

    if (op == ADD || op == ADC || op == INC) {
        uint64_t full = (uint64_t)left + right + (op == ADC && previous_carry);
        result = (uint32_t)full;
        carry = full > bound;
        overflow = (~(left ^ right) & (left ^ result) & sign_bit(width)) != 0;
    } else {
        uint64_t subtrahend = (uint64_t)right + (op == SBB && previous_carry);
        result = left - (uint32_t)subtrahend;
        carry = (uint64_t)left < subtrahend;
        overflow = ((left ^ right) & (left ^ result) & sign_bit(width)) != 0;
    }
    cpu->flags = basic_flags(result, width) |
                 (carry ? CF : 0u) | (overflow ? OF : 0u);
    if (op == INC || op == DEC) {
        cpu->flags = (cpu->flags & ~CF) | previous_carry;
    }
    return result & bound;
}

static uint32_t shift_value(Cpu *cpu, int op, uint32_t value, uint32_t count, int width)
{
    count &= 31u;
    value &= mask(width);
    if (!count) {
        return value;
    }

    uint32_t carry = 0;
    uint32_t result;
    if (op == SHL) {
        result = value << count;
        if (count <= (uint32_t)(8 * width)) {
            carry = (value >> (8 * width - count)) & 1u;
        }
    } else {
        result = op == SAR ? (uint32_t)(signed_value(value, width) >> count) :
                 value >> count;
        carry = (value >> (count - 1)) & 1u;
    }
    cpu->flags = basic_flags(result, width) | (carry ? CF : 0u);
    if (count == 1 && ((op == SHR && (value & sign_bit(width))) ||
                       (op == SHL && (!!(result & sign_bit(width)) != carry)))) {
        cpu->flags |= OF;
    }
    return result;
}

/* 0 halt, 1 interrupting power loss, 2 invalid bus/operation,
 * 3 invalid instruction address, 4 instruction budget exhausted.
 */
int mcu_run(Cpu *cpu, const Instruction *instructions, const int32_t *by_address,
            uint8_t *ram, const uint8_t *flash, uint64_t budget,
            BusRead bus_read, BusWrite bus_write)
{
    Bus bus = {cpu, ram, flash, bus_read, bus_write, 0};
    while (cpu->executed < budget) {
        if (cpu->interrupt_at && cpu->executed + 1 >= cpu->interrupt_at) {
            ++cpu->executed;
            return 1;
        }
        uint32_t address = cpu->pc - FLASH_BASE;
        if (address >= FLASH_SIZE || by_address[address] < 0) {
            return 3;
        }
        const Instruction *ins = &instructions[by_address[address]];
        const Operand *a = &ins->a;
        const Operand *b = &ins->b;
        const Operand *c = &ins->c;
        uint32_t x, y, result;
        int width = a->width;
        cpu->pc = ins->next;
        ++cpu->executed;

        switch (ins->op) {
        case MOV:
        case MOVZX:
            write_operand(&bus, a, read_operand(&bus, b));
            break;
        case MOVSX:
            y = read_operand(&bus, b);
            write_operand(&bus, a, (uint32_t)signed_value(y, b->width));
            break;
        case LEA:
            write_operand(&bus, a, address_of(cpu, b));
            break;
        case PUSH:
            push(&bus, read_operand(&bus, a));
            break;
        case POP:
            write_operand(&bus, a, pop(&bus));
            break;
        case CALL:
            x = read_operand(&bus, a);
            push(&bus, cpu->pc);
            cpu->pc = x;
            break;
        case RET:
            cpu->pc = pop(&bus);
            if (a->kind == IMM) {
                cpu->reg[STACK] += a->value;
            }
            break;
        case JMP:
            cpu->pc = read_operand(&bus, a);
            break;
        case JCC:
            if (condition(cpu->flags, ins->condition)) {
                cpu->pc = a->value;
            }
            break;
        case SETCC:
            write_operand(&bus, a, (uint32_t)condition(cpu->flags, ins->condition));
            break;
        case ADD:
        case ADC:
        case SUB:
        case SBB:
        case CMP:
        case INC:
        case DEC:
        case NEG:
            x = read_operand(&bus, a);
            if (ins->op == NEG) {
                y = x;
                x = 0;
            } else if (ins->op == INC || ins->op == DEC) {
                y = 1;
            } else {
                y = read_operand(&bus, b);
            }
            result = arithmetic(cpu, ins->op, x, y, width);
            if (ins->op != CMP) {
                write_operand(&bus, a, result);
            }
            break;
        case AND:
        case OR:
        case XOR:
        case TEST:
            x = read_operand(&bus, a);
            y = read_operand(&bus, b);
            result = ins->op == OR ? x | y : ins->op == XOR ? x ^ y : x & y;
            cpu->flags = basic_flags(result, width);
            if (ins->op != TEST) {
                write_operand(&bus, a, result);
            }
            break;
        case NOT:
            write_operand(&bus, a, ~read_operand(&bus, a));
            break;
        case SHL:
        case SHR:
        case SAR:
            x = read_operand(&bus, a);
            y = read_operand(&bus, b);
            write_operand(&bus, a, shift_value(cpu, ins->op, x, y, width));
            break;
        case ROL:
            x = read_operand(&bus, a);
            y = read_operand(&bus, b) & 31u;
            if (y) {
                uint32_t bits = (uint32_t)width * 8u;
                uint32_t distance = y % bits;
                result = distance ? (x << distance) | (x >> (bits - distance)) : x;
                cpu->flags = (cpu->flags & ~CF) | (result & 1u);
                if (y == 1u) {
                    uint32_t overflow = !!(result & sign_bit(width)) ^ (result & 1u);
                    cpu->flags = (cpu->flags & ~OF) | (overflow ? OF : 0u);
                }
                write_operand(&bus, a, result);
            }
            break;
        case IMUL: {
            x = read_operand(&bus, c->kind == NONE ? a : c);
            y = read_operand(&bus, b);
            int64_t product = (int64_t)signed_value(x, width) * signed_value(y, width);
            result = (uint32_t)product;
            cpu->flags = product == signed_value(result, width) ? 0u : CF | OF;
            write_operand(&bus, a, result);
            break;
        }
        case BT:
            x = read_operand(&bus, a);
            y = read_operand(&bus, b) & (uint32_t)(8 * width - 1);
            cpu->flags = (cpu->flags & ~CF) | ((x >> y) & 1u);
            break;
        case NOP:
            break;
        case XCHG:
            x = read_operand(&bus, a);
            y = read_operand(&bus, b);
            write_operand(&bus, a, y);
            write_operand(&bus, b, x);
            break;
        case LEAVE:
            cpu->reg[STACK] = cpu->reg[5];
            cpu->reg[5] = pop(&bus);
            break;
        case HLT:
            return 0;
        default:
            return 2;
        }

        if (bus.fault) {
            return bus.fault;
        }
    }
    return 4;
}
