#ifndef BROWNOUT_PLANNER_H
#define BROWNOUT_PLANNER_H

#include <stdint.h>

#define MAX_CHANNELS 12u
#define NO_CHANNEL MAX_CHANNELS
#define UNREACHABLE_TICK UINT32_MAX

typedef struct {
    uint32_t capture;
    uint32_t readout;
    uint32_t age;
} Channel;

typedef struct {
    uint32_t count;
    uint32_t spread;
    uint32_t publish_delay;
    uint32_t deadline;
    Channel channel[MAX_CHANNELS];
} Limits;

typedef struct {
    uint32_t valid;
    uint32_t stamp[MAX_CHANNELS];
} Samples;

typedef struct {
    uint32_t count;
    uint32_t order[MAX_CHANNELS];
    uint32_t ticks;
} Plan;

enum Policy {
    EXACT_STATIC,
    EXACT_PRUNED,
    REFRESH_ALL,
    BOOT_EXPIRY,
    NO_CASCADE,
    INDEX_ORDER,
    COMPLETION_STAMP,
    NOMINAL_TIMING,
    NO_PERSISTENCE,
    ENUMERATE_ALL_LAST,
    NOMINAL_FALLBACK,
    SEARCH_FALLBACK,
    SEARCH_WITH_EARLY_CHECKS,
    RESORT_PER_LAST,
    ORDERED_GREEDY,
    EXACT_LATEST_ONLY,
    EXACT_SINGLE_ATTEMPT,
    EXACT_FULL_SEARCH,
    POLICY_COUNT
};

int frame_fits(const Limits *limits, const Samples *samples, uint32_t publish);
int plan_fits(const Limits *limits, const Samples *samples, uint32_t start,
              const Plan *plan, uint32_t skip);
int choose_plan(const Limits *limits, const Samples *samples, uint32_t now,
                enum Policy policy, Plan *plan);
int32_t latest_launch(const Limits *limits, const Samples *samples, const Plan *plan);
uint32_t prune_plan(const Limits *limits, const Samples *samples, uint32_t now,
                    Plan *plan);

#endif
