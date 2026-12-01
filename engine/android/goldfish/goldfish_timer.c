#include "goldfish_timer.h"

#include <string.h>

void gf_timer_init(gf_timer *timer)
{
    if (timer != NULL) {
        memset(timer, 0, sizeof(*timer));
    }
}

uint32_t gf_timer_read(gf_timer *timer, uint32_t offset,
                       uint64_t virtual_time_ns)
{
    if (timer == NULL) {
        return 0u;
    }

    switch (offset) {
    case GF_TIMER_REG_TIME_LOW:
        timer->latched_time_ns = virtual_time_ns;
        return (uint32_t)timer->latched_time_ns;
    case GF_TIMER_REG_TIME_HIGH:
        return (uint32_t)(timer->latched_time_ns >> 32);
    default:
        return 0u;
    }
}

void gf_timer_write(gf_timer *timer, uint32_t offset, uint32_t value,
                    uint64_t virtual_time_ns)
{
    if (timer == NULL) {
        return;
    }

    switch (offset) {
    case GF_TIMER_REG_ALARM_HIGH:
        timer->alarm_time_ns =
            ((uint64_t)value << 32) | (timer->alarm_time_ns & UINT64_C(0xffffffff));
        break;
    case GF_TIMER_REG_ALARM_LOW:
        timer->alarm_time_ns =
            (timer->alarm_time_ns & UINT64_C(0xffffffff00000000)) | value;
        if (timer->alarm_time_ns <= virtual_time_ns) {
            timer->armed = false;
            timer->irq_level = true;
        } else {
            timer->armed = true;
            timer->irq_level = false;
        }
        break;
    case GF_TIMER_REG_CLEAR_INTERRUPT:
        timer->irq_level = false;
        break;
    case GF_TIMER_REG_CLEAR_ALARM:
        timer->armed = false;
        timer->irq_level = false;
        break;
    default:
        break;
    }
}

void gf_timer_advance(gf_timer *timer, uint64_t virtual_time_ns)
{
    if (timer != NULL && timer->armed &&
        virtual_time_ns >= timer->alarm_time_ns) {
        timer->armed = false;
        timer->irq_level = true;
    }
}

bool gf_timer_irq_level(const gf_timer *timer)
{
    return timer != NULL && timer->irq_level;
}

bool gf_timer_is_armed(const gf_timer *timer)
{
    return timer != NULL && timer->armed;
}
