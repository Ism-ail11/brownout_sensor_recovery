#include "planner.h"

typedef struct {
    int32_t key;
    uint32_t index;
} Rank;

typedef struct {
    Rank age[MAX_CHANNELS];
    Rank spread[MAX_CHANNELS];
    uint32_t count;
} DeadlineLists;

typedef struct {
    uint32_t age;
    uint32_t spread;
} Cursor;

static uint32_t bit(uint32_t index)
{
    return 1u << index;
}

static uint32_t duration(const Channel *channel)
{
    return channel->capture + channel->readout;
}

static int32_t minimum(int32_t a, int32_t b)
{
    return a < b ? a : b;
}

static void sort_ranks(Rank *ranks, uint32_t count)
{
    Rank scratch[MAX_CHANNELS];

    for (uint32_t width = 1; width < count; width *= 2) {
        for (uint32_t left = 0; left < count; left += 2 * width) {
            uint32_t mid = left + width < count ? left + width : count;
            uint32_t right = mid + width < count ? mid + width : count;
            uint32_t i = left;
            uint32_t j = mid;

            for (uint32_t k = left; k < right; ++k) {
                if (j == right || (i < mid && ranks[i].key <= ranks[j].key)) {
                    scratch[k] = ranks[i++];
                } else {
                    scratch[k] = ranks[j++];
                }
            }
        }
        for (uint32_t i = 0; i < count; ++i) {
            ranks[i] = scratch[i];
        }
    }
}

static void sort_lists(DeadlineLists *lists)
{
    sort_ranks(lists->age, lists->count);
    sort_ranks(lists->spread, lists->count);
}

/* The minimum of two keys for each active item is the smaller head of
 * the two sorted lists. Deleting an item retires it from both lists.
 */
static Rank next_deadline(const DeadlineLists *lists, Cursor *at, uint32_t active,
                          uint32_t readout)
{
    while (at->age < lists->count && !(active & bit(lists->age[at->age].index))) {
        ++at->age;
    }
    while (at->spread < lists->count &&
           !(active & bit(lists->spread[at->spread].index))) {
        ++at->spread;
    }
    Rank age = {INT32_MAX, NO_CHANNEL};
    Rank spread = age;
    if (at->age != lists->count) {
        age = lists->age[at->age];
    }
    if (at->spread != lists->count) {
        spread = lists->spread[at->spread];
        spread.key += (int32_t)readout;
    }
    if (age.key < spread.key ||
        (age.key == spread.key && age.index > spread.index)) {
        return age;
    }
    return spread;
}

int frame_fits(const Limits *limits, const Samples *samples, uint32_t publish)
{
    uint32_t earliest = publish;
    uint32_t latest = 0;

    if (publish > limits->deadline ||
        samples->valid != (bit(limits->count) - 1u)) {
        return 0;
    }
    for (uint32_t i = 0; i < limits->count; ++i) {
        uint32_t stamp = samples->stamp[i];

        if (stamp > publish || publish - stamp > limits->channel[i].age) {
            return 0;
        }
        if (stamp < earliest) {
            earliest = stamp;
        }
        if (stamp > latest) {
            latest = stamp;
        }
    }
    return latest - earliest <= limits->spread;
}

int plan_fits(const Limits *limits, const Samples *samples, uint32_t start,
              const Plan *plan, uint32_t skip)
{
    Samples projected;
    projected.valid = samples->valid;
    for (uint32_t i = 0; i < limits->count; ++i) {
        projected.stamp[i] = samples->stamp[i];
    }
    for (uint32_t pos = 0; pos < plan->count; ++pos) {
        if (pos == skip) {
            continue;
        }
        uint32_t i = plan->order[pos];
        const Channel *channel = &limits->channel[i];

        projected.stamp[i] = start + channel->capture;
        projected.valid |= bit(i);
        start += duration(channel);
    }
    return frame_fits(limits, &projected, start + limits->publish_delay);
}

static void save_plan(Plan *destination, const Plan *source)
{
    destination->count = source->count;
    destination->ticks = source->ticks;
    for (uint32_t i = 0; i < source->count; ++i) {
        destination->order[i] = source->order[i];
    }
}

int32_t latest_launch(const Limits *limits, const Samples *samples, const Plan *plan)
{
    /* Apply to a plan already validated at its planning timestamp. */
    int32_t horizon = INT32_MAX;
    int32_t work = (int32_t)plan->ticks;
    int32_t delay = (int32_t)limits->publish_delay;
    if (limits->deadline != UNREACHABLE_TICK) {
        horizon = (int32_t)limits->deadline - delay - work;
    }
    uint32_t mask = 0;
    for (uint32_t j = 0; j < plan->count; ++j) {
        mask |= bit(plan->order[j]);
    }
    int32_t final_capture = 0;
    if (plan->count != 0) {
        uint32_t last = plan->order[plan->count - 1];
        final_capture = work - (int32_t)limits->channel[last].readout;
    }
    for (uint32_t i = 0; i < limits->count; ++i) {
        if (mask & bit(i)) {
            continue;
        }
        int32_t stamp = (int32_t)samples->stamp[i];
        horizon = minimum(horizon, stamp + (int32_t)limits->channel[i].age - delay - work);
        if (plan->count != 0) {
            horizon = minimum(horizon, stamp + (int32_t)limits->spread - final_capture);
        }
    }
    return horizon;
}

static void build_order(const Limits *limits, uint32_t mask, uint32_t last,
                        uint32_t last_readout, int index_order, Plan *plan)
{
    Rank ranks[MAX_CHANNELS];
    uint32_t count = 0;
    plan->ticks = 0;

    for (uint32_t i = 0; i < limits->count; ++i) {
        if (!(mask & bit(i))) {
            continue;
        }
        const Channel *channel = &limits->channel[i];
        uint32_t ticks = duration(channel);
        plan->ticks += ticks;
        if (i == last) {
            continue;
        }

        /* In reverse, a job must complete by its allowed tail plus length. */
        int32_t offset = (int32_t)channel->readout;
        int32_t age_tail = (int32_t)channel->age -
                           (int32_t)limits->publish_delay - offset;
        int32_t spread_tail = (int32_t)limits->spread +
                              (int32_t)last_readout - offset;
        ranks[count].key = -(minimum(age_tail, spread_tail) + (int32_t)ticks);
        ranks[count++].index = i;
    }
    if (!index_order) {
        sort_ranks(ranks, count);
    }
    for (uint32_t i = 0; i < count; ++i) {
        plan->order[i] = ranks[i].index;
    }
    if (last != NO_CHANNEL) {
        plan->order[count++] = last;
    }
    plan->count = count;
}

static uint32_t required_reads(const Limits *limits, const Samples *samples,
                               uint32_t now, uint32_t last, uint32_t last_readout,
                               int single_pass)
{
    Rank ranks[MAX_CHANNELS];
    uint32_t count = 0;
    uint32_t mask = 0;
    uint32_t end = now;

    if (last != NO_CHANNEL) {
        mask = bit(last);
        end += duration(&limits->channel[last]);
    }
    const uint32_t initial_end = end;
    for (uint32_t i = 0; i < limits->count; ++i) {
        if (i == last) {
            continue;
        }
        int32_t deadline = -1;
        if ((samples->valid & bit(i)) &&
            (last != NO_CHANNEL || samples->stamp[i] + limits->spread >= now)) {
            int32_t stamp = (int32_t)samples->stamp[i];
            deadline = stamp + minimum((int32_t)limits->channel[i].age -
                                        (int32_t)limits->publish_delay,
                                       (int32_t)limits->spread + (int32_t)last_readout);
        }
        ranks[count].key = deadline;
        ranks[count++].index = i;
    }

    sort_ranks(ranks, count);
    for (uint32_t j = 0; j < count; ++j) {
        uint32_t horizon = single_pass ? initial_end : end;
        if (ranks[j].key >= (int32_t)horizon) {
            break;
        }
        uint32_t i = ranks[j].index;
        mask |= bit(i);
        end += duration(&limits->channel[i]);
    }
    return mask;
}

static int common_readout(const Limits *limits)
{
    uint32_t first = limits->channel[0].readout;
    for (uint32_t i = 1; i < limits->count; ++i) {
        if (limits->channel[i].readout != first) {
            return 0;
        }
    }
    return 1;
}

static int try_order(const Limits *limits, const Samples *samples, uint32_t now,
                     uint32_t last, uint32_t last_readout, uint32_t mask,
                     int index_order, Plan *best)
{
    Plan candidate;
    if (mask == 0 || (index_order && (mask >> (last + 1)) != 0)) {
        return 0;
    }
    build_order(limits, mask, last, last_readout, index_order, &candidate);
    if (candidate.ticks >= best->ticks ||
        !plan_fits(limits, samples, now, &candidate, NO_CHANNEL)) {
        return 0;
    }
    save_plan(best, &candidate);
    return 1;
}

static int choose_shared_order(const Limits *limits, const Samples *samples,
                               uint32_t now, uint32_t must_read, uint32_t required_ticks,
                               uint32_t tested_last, Plan *best)
{
    DeadlineLists keep;
    DeadlineLists order;
    uint32_t n = limits->count;
    uint32_t all = bit(n) - 1u;

    keep.count = 0;
    order.count = n;
    /* Descending index within a tie in reverse gives stable forward order. */
    for (uint32_t i = n; i > 0; ) {
        --i;
        const Channel *channel = &limits->channel[i];
        int32_t age = (int32_t)channel->age - (int32_t)limits->publish_delay;
        int32_t spread = (int32_t)limits->spread;
        uint32_t position = n - 1 - i;
        order.age[position] = (Rank){(int32_t)channel->capture + age, i};
        order.spread[position] = (Rank){(int32_t)channel->capture + spread, i};
        if (!(must_read & bit(i))) {
            uint32_t j = keep.count++;
            int32_t stamp = (int32_t)samples->stamp[i];
            keep.age[j] = (Rank){stamp + age, i};
            keep.spread[j] = (Rank){stamp + spread, i};
        }
    }
    sort_lists(&keep);
    sort_lists(&order);

    for (uint32_t last = 0; last < n; ++last) {
        const Channel *tail = &limits->channel[last];
        uint32_t readout = tail->readout;
        if (last == tested_last || readout + limits->publish_delay > tail->age) {
            continue;
        }
        uint32_t saved = all & ~(must_read | bit(last));
        uint32_t ticks = required_ticks;
        if (!(must_read & bit(last))) {
            ticks += duration(tail);
        }
        Cursor at = {0, 0};
        while (saved) {
            Rank entry = next_deadline(&keep, &at, saved, readout);
            if (entry.key >= (int32_t)(now + ticks)) {
                break;
            }
            saved &= ~bit(entry.index);
            ticks += duration(&limits->channel[entry.index]);
        }
        if (ticks >= best->ticks || now + ticks + limits->publish_delay > limits->deadline) {
            continue;
        }

        uint32_t to_order = all & ~(saved | bit(last));
        uint32_t reverse[MAX_CHANNELS];
        uint32_t count = 1;
        uint32_t elapsed = duration(tail);
        at = (Cursor){0, 0};
        reverse[0] = last;
        while (to_order) {
            Rank entry = next_deadline(&order, &at, to_order, readout);
            uint32_t i = entry.index;
            elapsed += duration(&limits->channel[i]);
            if ((int32_t)elapsed > entry.key) {
                break;
            }
            reverse[count++] = i;
            to_order &= ~bit(i);
        }
        if (to_order == 0) {
            best->count = count;
            best->ticks = ticks;
            for (uint32_t j = 0; j < count; ++j) {
                best->order[j] = reverse[count - 1 - j];
            }
        }
    }
    return best->ticks != UNREACHABLE_TICK;
}

/* Ending a mandatory set at its longest readout gives a lower bound on
 * the latest capture time of every feasible superset.
 */
static int mandatory_bound(const Limits *limits, const Samples *samples, uint32_t now,
                           uint32_t *must_read, uint32_t *ticks, uint32_t *last)
{
    uint32_t mask = 0;
    uint32_t work = 0;
    uint32_t tail = NO_CHANNEL;
    uint32_t longest = 0;
    uint32_t prior;
    do {
        prior = mask;
        for (uint32_t i = 0; i < limits->count; ++i) {
            if (mask & bit(i)) {
                continue;
            }
            const Channel *channel = &limits->channel[i];
            uint32_t stamp = samples->stamp[i];
            if ((samples->valid & bit(i)) &&
                now + work + limits->publish_delay - stamp <= channel->age &&
                now + work - longest - stamp <= limits->spread) {
                continue;
            }
            if (channel->readout + limits->publish_delay > channel->age) {
                return 0;
            }
            mask |= bit(i);
            work += duration(channel);
            if (tail == NO_CHANNEL || channel->readout > longest) {
                tail = i;
                longest = channel->readout;
            }
        }
    } while (mask != prior);
    *must_read = mask;
    *ticks = work;
    *last = tail;
    return tail != NO_CHANNEL && now + work + limits->publish_delay <= limits->deadline;
}

static int choose_greedy(const Limits *limits, const Samples *samples,
                         uint32_t now, Plan *best)
{
    uint32_t last = NO_CHANNEL;
    uint32_t longest_readout = 0;
    for (uint32_t i = 0; i < limits->count; ++i) {
        const Channel *channel = &limits->channel[i];
        uint32_t stamp = samples->stamp[i];
        int must_read = !(samples->valid & bit(i)) ||
            now + limits->publish_delay - stamp > channel->age ||
            now - stamp > limits->spread;
        if (must_read && (last == NO_CHANNEL || channel->readout > longest_readout)) {
            last = i;
            longest_readout = channel->readout;
        }
    }
    if (last == NO_CHANNEL) {
        return 0;
    }
    uint32_t mask = required_reads(limits, samples, now, last, longest_readout, 0);
    return try_order(limits, samples, now, last, longest_readout, mask, 0, best);
}

/* Baselines use the same ordering when one is feasible for their fixed mask.
 * A baseline still attempts its reads when the upper-bound projection fails.
 */
static void choose_fixed_mask(const Limits *limits, const Samples *samples,
                              uint32_t now, uint32_t mask, Plan *best)
{
    if (mask == 0) {
        best->ticks = 0;
        return;
    }
    for (uint32_t i = 0; i < limits->count; ++i) {
        if (mask & bit(i)) {
            try_order(limits, samples, now, i, limits->channel[i].readout,
                      mask, 0, best);
        }
    }
    if (best->ticks == UNREACHABLE_TICK) {
        build_order(limits, mask, NO_CHANNEL, limits->channel[0].readout, 1, best);
    }
}

int choose_plan(const Limits *limits, const Samples *samples, uint32_t now,
                enum Policy policy, Plan *best)
{
    best->count = 0;
    best->ticks = UNREACHABLE_TICK;
    if (policy == REFRESH_ALL || policy == BOOT_EXPIRY) {
        uint32_t mask = bit(limits->count) - 1u;
        if (policy == BOOT_EXPIRY) {
            mask &= ~samples->valid;
            for (uint32_t i = 0; i < limits->count; ++i) {
                if ((samples->valid & bit(i)) &&
                    now - samples->stamp[i] > limits->channel[i].age) {
                    mask |= bit(i);
                }
            }
        }
        choose_fixed_mask(limits, samples, now, mask, best);
        return 1;
    }

    if (frame_fits(limits, samples, now + limits->publish_delay)) {
        best->ticks = 0;
        return 1;
    }
    if (now + limits->publish_delay > limits->deadline) {
        return 0;
    }
    int index_order = policy == INDEX_ORDER;
    int single_pass = policy == NO_CASCADE;
    if (!index_order && policy != ENUMERATE_ALL_LAST && common_readout(limits)) {
        uint32_t readout = limits->channel[0].readout;
        uint32_t mask = required_reads(limits, samples, now, NO_CHANNEL,
                                       readout, single_pass);
        return try_order(limits, samples, now, NO_CHANNEL, readout, mask, 0, best);
    }
    if (policy == ORDERED_GREEDY) {
        return choose_greedy(limits, samples, now, best);
    }
    if (!index_order && !single_pass && policy != RESORT_PER_LAST &&
        policy != ENUMERATE_ALL_LAST) {
        if (policy == EXACT_FULL_SEARCH) {
            uint32_t missing = (bit(limits->count) - 1u) & ~samples->valid;
            uint32_t ticks = 0;
            for (uint32_t i = 0; i < limits->count; ++i) {
                if (missing & bit(i)) {
                    ticks += duration(&limits->channel[i]);
                }
            }
            return choose_shared_order(limits, samples, now, missing, ticks, NO_CHANNEL,
                                       best);
        }
        uint32_t must_read;
        uint32_t ticks;
        uint32_t last;
        if (!mandatory_bound(limits, samples, now, &must_read, &ticks, &last)) {
            return 0;
        }
        if (try_order(limits, samples, now, last, limits->channel[last].readout,
                      must_read, 0, best)) {
            return 1;
        }
        return choose_shared_order(limits, samples, now, must_read, ticks, last, best);
    }
    for (uint32_t last = 0; last < limits->count; ++last) {
        uint32_t readout = limits->channel[last].readout;
        uint32_t mask = required_reads(limits, samples, now, last, readout,
                                       single_pass);
        try_order(limits, samples, now, last, readout, mask, index_order, best);
    }
    return best->ticks != UNREACHABLE_TICK;
}

uint32_t prune_plan(const Limits *limits, const Samples *samples, uint32_t now,
                    Plan *plan)
{
    uint32_t removed = 0;
    uint32_t position = 0;

    while (position < plan->count) {
        if (!plan_fits(limits, samples, now, plan, position)) {
            ++position;
            continue;
        }
        plan->ticks -= duration(&limits->channel[plan->order[position]]);
        for (uint32_t i = position + 1; i < plan->count; ++i) {
            plan->order[i - 1] = plan->order[i];
        }
        --plan->count;
        ++removed;
    }
    return removed;
}
