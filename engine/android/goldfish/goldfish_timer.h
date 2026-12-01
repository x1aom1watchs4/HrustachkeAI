#ifndef WEARCORE_GOLDFISH_TIMER_H
#define WEARCORE_GOLDFISH_TIMER_H

#include <stdbool.h>
#include <stdint.h>

enum {
    GF_TIMER_REG_TIME_LOW = 0x00,
    GF_TIMER_REG_TIME_HIGH = 0x04,
    GF_TIMER_REG_ALARM_LOW = 0x08,
    GF_TIMER_REG_ALARM_HIGH = 0x0c,
    GF_TIMER_REG_CLEAR_INTERRUPT = 0x10,
    GF_TIMER_REG_CLEAR_ALARM = 0x14
};

typedef struct gf_timer {
    uint64_t latched_time_ns;
    uint64_t alarm_time_ns;
    bool armed;
    bool irq_level;
} gf_timer;

void gf_timer_init(gf_timer *timer);
uint32_t gf_timer_read(gf_timer *timer, uint32_t offset,
                       uint64_t virtual_time_ns);
void gf_timer_write(gf_timer *timer, uint32_t offset, uint32_t value,
                    uint64_t virtual_time_ns);
void gf_timer_advance(gf_timer *timer, uint64_t virtual_time_ns);
bool gf_timer_irq_level(const gf_timer *timer);
bool gf_timer_is_armed(const gf_timer *timer);

#endif
