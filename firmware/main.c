#include "planner.h"
#include "protocol.h"

#define TIMING_LEVELS 8u

typedef struct {
    Samples samples;
    uint32_t value[MAX_CHANNELS];
    uint32_t active_slot[MAX_CHANNELS];
    uint32_t both;
} Cache;

static uint32_t read_reg(uint32_t offset)
{
    return *(volatile uint32_t *)(DEVICE + offset);
}

static void write_reg(uint32_t offset, uint32_t value)
{
    *(volatile uint32_t *)(DEVICE + offset) = value;
}

static volatile uint32_t *slot(uint32_t channel, uint32_t index)
{
    return (volatile uint32_t *)(FRAM + (channel * 2u + index) * 12u);
}

static void load_cache(Cache *cache, uint32_t count)
{
    cache->samples.valid = 0;
    cache->both = 0;
    for (uint32_t i = 0; i < count; ++i) {
        volatile uint32_t *first = slot(i, 0);
        volatile uint32_t *second = slot(i, 1);
        int first_valid = first[0] == VALID_MARKER;
        int second_valid = second[0] == VALID_MARKER;
        if (first_valid && second_valid) {
            cache->both |= 1u << i;
        }
        uint32_t index = second_valid && (!first_valid || second[1] > first[1]);
        volatile uint32_t *selected = index ? second : first;

        cache->active_slot[i] = index;
        cache->samples.stamp[i] = 0;
        cache->value[i] = 0;
        if (first_valid || second_valid) {
            cache->samples.valid |= 1u << i;
            cache->samples.stamp[i] = selected[1];
            cache->value[i] = selected[2];
        }
    }
}

static uint32_t compatible_history(const Limits *limits, Cache *cache, uint32_t now)
{
    uint32_t n = limits->count;
    if (cache->both == 0 || cache->samples.valid != (1u << n) - 1u) {
        return 0;
    }
    uint32_t publish = now + limits->publish_delay;
    if (publish > limits->deadline) {
        return 0;
    }
    for (uint32_t i = 0; i < n; ++i) {
        if (publish - cache->samples.stamp[i] > limits->channel[i].age) {
            return 0;
        }
    }
    uint32_t earlier[MAX_CHANNELS];
    uint32_t latest = 0;
    for (uint32_t i = 0; i < n; ++i) {
        if (cache->samples.stamp[i] > latest) {
            latest = cache->samples.stamp[i];
        }
        if (cache->both & (1u << i)) {
            earlier[i] = slot(i, 1u - cache->active_slot[i])[1];
        }
    }

    uint32_t mask;
    for (;;) {
        uint32_t bound = latest;
        mask = 0;
        for (uint32_t i = 0; i < n; ++i) {
            uint32_t stamp = cache->samples.stamp[i];
            if (stamp > latest) {
                if (!(cache->both & (1u << i)) || earlier[i] > latest) {
                    return 0;
                }
                stamp = earlier[i];
                mask |= 1u << i;
            }
            if (publish - stamp > limits->channel[i].age) {
                return 0;
            }
            if (stamp + limits->spread < bound) {
                bound = stamp + limits->spread;
            }
        }
        if (bound == latest) {
            break;
        }
        /* This channel cannot supply a later sample as the bound falls. */
        latest = bound;
    }
    for (uint32_t i = 0; i < n; ++i) {
        if (mask & (1u << i)) {
            cache->samples.stamp[i] = earlier[i];
            cache->value[i] = slot(i, 1u - cache->active_slot[i])[2];
        }
    }
    return mask;
}

static int choose_with_cache(const Limits *limits, Cache *cache, uint32_t start,
                              enum Policy policy, Plan *plan, uint32_t *history)
{
    *history = 0;
    if (cache->both && policy != EXACT_LATEST_ONLY &&
        policy != REFRESH_ALL && policy != BOOT_EXPIRY) {
        if (frame_fits(limits, &cache->samples, start + limits->publish_delay) ||
            (*history = compatible_history(limits, cache, start))) {
            plan->count = 0;
            plan->ticks = 0;
            return 1;
        }
    }
    return choose_plan(limits, &cache->samples, start, policy, plan);
}

static void acquire_sample(Cache *cache, uint32_t i, int persist)
{
    write_reg(TAKE_SAMPLE, i);
    uint32_t stamp = read_reg(SAMPLE_TIME);
    uint32_t value = read_reg(SAMPLE_VALUE);
    if (persist) {
        uint32_t index = 1u - cache->active_slot[i];
        volatile uint32_t *target = slot(i, index);

        target[0] = 0;
        target[1] = stamp;
        target[2] = value;
        target[0] = VALID_MARKER;
        cache->active_slot[i] = index;
    } else {
        write_reg(WRITE_PADDING, 1);
    }
    cache->samples.stamp[i] = stamp;
    cache->samples.valid |= 1u << i;
    cache->value[i] = value;
}

static void load_limits(Limits *limits, enum Policy policy)
{
    limits->count = read_reg(CHANNELS);
    limits->spread = read_reg(SPREAD);
    limits->publish_delay = read_reg(PUBLISH_TICKS);
    limits->deadline = read_reg(DEADLINE);
    for (uint32_t i = 0; i < limits->count; ++i) {
        uint32_t base = CHANNEL_BASE + CHANNEL_STRIDE * i;
        Channel *channel = &limits->channel[i];

        channel->capture = read_reg(base);
        channel->readout = read_reg(base + 4u);
        channel->age = read_reg(base + 8u);
        if (policy == NOMINAL_TIMING) {
            channel->capture = read_reg(base + 12u);
            channel->readout = read_reg(base + 16u);
        } else if (policy == COMPLETION_STAMP) {
            channel->capture += channel->readout;
            channel->readout = 0;
        }
    }
}

static int load_minimum(Limits *minimum, const Limits *maximum)
{
    int uncertain = 0;
    minimum->count = maximum->count;
    minimum->spread = maximum->spread;
    minimum->publish_delay = maximum->publish_delay;
    minimum->deadline = maximum->deadline;
    for (uint32_t i = 0; i < maximum->count; ++i) {
        uint32_t base = CHANNEL_BASE + CHANNEL_STRIDE * i;
        Channel *shortest = &minimum->channel[i];
        const Channel *longest = &maximum->channel[i];

        shortest->capture = read_reg(base + 20u);
        shortest->readout = read_reg(base + 24u);
        shortest->age = longest->age;
        if (shortest->capture != longest->capture ||
            shortest->readout != longest->readout) {
            uncertain = 1;
        }
    }
    return uncertain;
}

static void set_timing_level(Limits *target, const Limits *minimum,
                             const Limits *maximum, uint32_t level)
{
    target->count = maximum->count;
    target->spread = maximum->spread;
    target->publish_delay = maximum->publish_delay;
    target->deadline = maximum->deadline;
    for (uint32_t i = 0; i < target->count; ++i) {
        Channel *channel = &target->channel[i];
        const Channel *shortest = &minimum->channel[i];
        const Channel *longest = &maximum->channel[i];

        channel->capture = shortest->capture +
            (longest->capture - shortest->capture) * level / TIMING_LEVELS;
        channel->readout = shortest->readout +
            (longest->readout - shortest->readout) * level / TIMING_LEVELS;
        channel->age = longest->age;
    }
}

static int fallback_plan(Limits *limits, const Samples *samples, Plan *plan,
                         enum Policy policy, uint32_t *level)
{
    Limits minimum;
    Limits trial;
    Plan candidate;
    if (!load_minimum(&minimum, limits)) {
        return 0;
    }
    write_reg(WAIT_TICKS, read_reg(FALLBACK_TICKS));
    uint32_t now = read_reg(CLOCK);

    uint32_t low = policy == NOMINAL_FALLBACK ? TIMING_LEVELS / 2u : 0u;
    set_timing_level(&trial, &minimum, limits, low);
    if (!choose_plan(&trial, samples, now, EXACT_STATIC, plan)) {
        return 0;
    }
    if (policy != NOMINAL_FALLBACK) {
        uint32_t high = TIMING_LEVELS;
        while (high - low > 1u) {
            uint32_t mid = (low + high) / 2u;
            set_timing_level(&trial, &minimum, limits, mid);
            if (choose_plan(&trial, samples, now, EXACT_STATIC, &candidate)) {
                low = mid;
                plan->count = candidate.count;
                plan->ticks = candidate.ticks;
                for (uint32_t i = 0; i < candidate.count; ++i) {
                    plan->order[i] = candidate.order[i];
                }
            } else {
                high = mid;
            }
        }
    }
    set_timing_level(limits, &minimum, limits, low);
    *level = low;
    return 1;
}

static int can_finish_at_minimum(const Limits *limits, const Samples *samples,
                                 const Plan *remaining, uint32_t now)
{
    Limits minimum;
    load_minimum(&minimum, limits);
    return plan_fits(&minimum, samples, now, remaining, NO_CHANNEL);
}

static int possibly_reusable(const Limits *limits, const Samples *samples,
                             const Plan *remaining, uint32_t earliest_publication)
{
    for (uint32_t pos = 0; pos < remaining->count; ++pos) {
        uint32_t i = remaining->order[pos];
        if ((samples->valid & (1u << i)) &&
            earliest_publication - samples->stamp[i] <= limits->channel[i].age) {
            return 1;
        }
    }
    return 0;
}

static void pop_read(Plan *plan, uint32_t ticks)
{
    for (uint32_t i = 1; i < plan->count; ++i) {
        plan->order[i - 1] = plan->order[i];
    }
    --plan->count;
    plan->ticks -= ticks;
}

void firmware_entry(void)
{
    enum Policy policy = (enum Policy)read_reg(POLICY);
    Limits limits;
    Cache cache;
    Plan remaining;
    uint32_t trim_delay = read_reg(TRIM_TICKS);
    int timed = read_reg(PLANNER_RATE) != 0;

    load_limits(&limits, policy);
    load_cache(&cache, limits.count);

    write_reg(WAIT_TICKS, read_reg(PLAN_TICKS));
    uint32_t start = read_reg(CLOCK);
    write_reg(PLAN_BEGIN, 1);
    uint32_t history = 0;
    int feasible = choose_with_cache(&limits, &cache, start, policy, &remaining, &history);
    uint32_t level = TIMING_LEVELS;
    if (!feasible && (policy == NOMINAL_FALLBACK || policy == SEARCH_FALLBACK ||
                      policy == SEARCH_WITH_EARLY_CHECKS)) {
        feasible = fallback_plan(&limits, &cache.samples, &remaining, policy, &level);
    }
    int certificate = timed && policy != REFRESH_ALL && policy != BOOT_EXPIRY;
    int32_t launch = feasible && certificate ?
        latest_launch(&limits, &cache.samples, &remaining) : INT32_MAX;
    write_reg(PLAN_END, 1);
    if (!feasible) {
        write_reg(OUTCOME, INFEASIBLE);
        return;
    }
    if (certificate && (int32_t)read_reg(CLOCK) > launch) {
        if (policy == EXACT_SINGLE_ATTEMPT) {
            write_reg(OUTCOME, REJECTED);
            return;
        }
        uint32_t now = read_reg(CLOCK);
        uint32_t retry_start = now + (now - start);
        write_reg(LAUNCH_RETRY, 1);
        write_reg(PLAN_BEGIN, 1);
        if (history) {
            load_cache(&cache, limits.count);
        }
        feasible = choose_with_cache(&limits, &cache, retry_start, policy, &remaining, &history);
        launch = feasible ? latest_launch(&limits, &cache.samples, &remaining) : -1;
        write_reg(PLAN_END, 1);
        if (!feasible || (int32_t)read_reg(CLOCK) > launch) {
            write_reg(OUTCOME, REJECTED);
            return;
        }
    }

    write_reg(PLANNED_TICKS, remaining.ticks);
    write_reg(PLANNED_READS, remaining.count);
    write_reg(PLAN_LEVEL, level);
    while (remaining.count != 0) {
        uint32_t i = remaining.order[0];
        const Channel *channel = &limits.channel[i];
        uint32_t upper = channel->capture + channel->readout;
        uint32_t begin = read_reg(CLOCK);

        acquire_sample(&cache, i, policy != NO_PERSISTENCE);
        pop_read(&remaining, upper);
        uint32_t now = read_reg(CLOCK);
        if (policy == SEARCH_WITH_EARLY_CHECKS && level < TIMING_LEVELS &&
            remaining.count != 0) {
            write_reg(PLAN_BEGIN, 1);
            int ready = frame_fits(&limits, &cache.samples, now + limits.publish_delay);
            int may_finish = ready ||
                can_finish_at_minimum(&limits, &cache.samples, &remaining, now);
            write_reg(PLAN_END, 1);

            if (ready &&
                (!timed || frame_fits(&limits, &cache.samples,
                                     read_reg(CLOCK) + limits.publish_delay))) {
                write_reg(EARLY_EXIT, 1);
                break;
            }
            if (!may_finish) {
                write_reg(EARLY_EXIT, 2);
                write_reg(OUTCOME, REJECTED);
                return;
            }
        }
        if (policy == EXACT_PRUNED && remaining.count != 0 &&
            now - begin > 0 && now - begin < upper) {
            write_reg(PLAN_BEGIN, 1);
            if (possibly_reusable(&limits, &cache.samples, &remaining,
                                  now + trim_delay + limits.publish_delay) &&
                plan_fits(&limits, &cache.samples, now + trim_delay,
                          &remaining, NO_CHANNEL)) {
                write_reg(WAIT_TICKS, trim_delay);
                uint32_t pruned = prune_plan(&limits, &cache.samples,
                                             read_reg(CLOCK), &remaining);
                write_reg(PRUNED, pruned);
            }
            write_reg(PLAN_END, 1);
        }
    }

    write_reg(WAIT_TICKS, limits.publish_delay);
    if (!frame_fits(&limits, &cache.samples, read_reg(CLOCK))) {
        write_reg(OUTCOME, REJECTED);
        return;
    }
    for (uint32_t i = 0; i < limits.count; ++i) {
        uint32_t offset = FRAME_BASE + i * FRAME_STRIDE;
        write_reg(offset, cache.samples.stamp[i]);
        write_reg(offset + 4u, cache.value[i]);
    }
    write_reg(OUTCOME, PUBLISHED);
    if (history) {
        write_reg(HISTORY_REUSE, 1);
    }
}
