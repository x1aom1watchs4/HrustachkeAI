#include "goldfish_timer.h"

#include <assert.h>
#include <stdio.h>

int main(void)
{
    gf_timer timer;

    gf_timer_init(&timer);
    assert(gf_timer_read(&timer, GF_TIMER_REG_TIME_LOW,
                         UINT64_C(0x1122334455667788)) == UINT32_C(0x55667788));
    assert(gf_timer_read(&timer, GF_TIMER_REG_TIME_HIGH, 0u) ==
           UINT32_C(0x11223344));

    gf_timer_write(&timer, GF_TIMER_REG_ALARM_HIGH, 1u, 0u);
    gf_timer_write(&timer, GF_TIMER_REG_ALARM_LOW, 0x1000u, 0u);
    assert(gf_timer_is_armed(&timer));
    assert(!gf_timer_irq_level(&timer));

    gf_timer_advance(&timer, UINT64_C(0x10000ffff));
    assert(gf_timer_is_armed(&timer));
    assert(!gf_timer_irq_level(&timer));

    gf_timer_advance(&timer, UINT64_C(0x100001000));
    assert(!gf_timer_is_armed(&timer));
    assert(gf_timer_irq_level(&timer));

    gf_timer_write(&timer, GF_TIMER_REG_CLEAR_INTERRUPT, 0u, 0u);
    assert(!gf_timer_irq_level(&timer));

    gf_timer_write(&timer, GF_TIMER_REG_ALARM_HIGH, 0u, 0u);
    gf_timer_write(&timer, GF_TIMER_REG_ALARM_LOW, 10u, 20u);
    assert(gf_timer_irq_level(&timer));
    assert(!gf_timer_is_armed(&timer));

    gf_timer_write(&timer, GF_TIMER_REG_CLEAR_ALARM, 0u, 20u);
    assert(gf_timer_irq_level(&timer));
    assert(!gf_timer_is_armed(&timer));
    gf_timer_write(&timer, GF_TIMER_REG_CLEAR_INTERRUPT, 0u, 20u);
    assert(!gf_timer_irq_level(&timer));

    gf_timer_write(&timer, GF_TIMER_REG_ALARM_HIGH, 0u, 0u);
    gf_timer_write(&timer, GF_TIMER_REG_ALARM_LOW, 100u, 0u);
    assert(gf_timer_is_armed(&timer));
    gf_timer_write(&timer, GF_TIMER_REG_CLEAR_ALARM, 0u, 1u);
    assert(!gf_timer_is_armed(&timer));
    assert(!gf_timer_irq_level(&timer));

    puts("PASS: legacy Goldfish timer register and alarm tests");
    return 0;
}
