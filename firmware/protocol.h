#ifndef BROWNOUT_PROTOCOL_H
#define BROWNOUT_PROTOCOL_H

#include <stdint.h>

#define DEVICE 0x40000000u
#define FRAM 0x41000000u
#define VALID_MARKER 0x51a7f00du

enum Register {
    CLOCK = 0x00,
    CHANNELS = 0x04,
    SPREAD = 0x08,
    PUBLISH_TICKS = 0x0c,
    DEADLINE = 0x10,
    POLICY = 0x14,
    PLAN_TICKS = 0x18,
    TRIM_TICKS = 0x1c,
    TAKE_SAMPLE = 0x20,
    SAMPLE_TIME = 0x24,
    SAMPLE_VALUE = 0x28,
    WAIT_TICKS = 0x2c,
    PLAN_BEGIN = 0x30,
    PLAN_END = 0x34,
    OUTCOME = 0x38,
    PRUNED = 0x3c,
    PLANNED_TICKS = 0x40,
    PLANNED_READS = 0x44,
    WRITE_PADDING = 0x48,
    PLAN_LEVEL = 0x4c,
    FALLBACK_TICKS = 0x50,
    EARLY_EXIT = 0x54,
    PLANNER_RATE = 0x58,
    LAUNCH_RETRY = 0x5c,
    HISTORY_REUSE = 0x60,
    CHANNEL_BASE = 0x100,
    CHANNEL_STRIDE = 28,
    FRAME_BASE = 0x300,
    FRAME_STRIDE = 8
};

enum Outcome {
    PUBLISHED = 1,
    INFEASIBLE = 2,
    REJECTED = 3
};

#endif
