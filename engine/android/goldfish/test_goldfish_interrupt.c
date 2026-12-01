#include "goldfish_interrupt.h"

#include <assert.h>
#include <stdio.h>

int main(void)
{
    gf_interrupt_controller controller;

    gf_irq_init(&controller);
    gf_irq_set_level(&controller, 5u, true);
    assert(!gf_irq_parent_level(&controller));
    assert(gf_irq_read(&controller, GF_IRQ_REG_STATUS) == 0u);

    gf_irq_write(&controller, GF_IRQ_REG_ENABLE, 5u);
    assert(gf_irq_parent_level(&controller));
    assert(gf_irq_read(&controller, GF_IRQ_REG_STATUS) == 1u);
    assert(gf_irq_read(&controller, GF_IRQ_REG_NUMBER) == 5u);

    gf_irq_set_level(&controller, 2u, true);
    gf_irq_write(&controller, GF_IRQ_REG_ENABLE, 2u);
    assert(gf_irq_read(&controller, GF_IRQ_REG_STATUS) == 2u);
    assert(gf_irq_read(&controller, GF_IRQ_REG_NUMBER) == 2u);

    gf_irq_write(&controller, GF_IRQ_REG_DISABLE, 2u);
    assert(gf_irq_read(&controller, GF_IRQ_REG_STATUS) == 1u);
    assert(gf_irq_parent_level(&controller));

    gf_irq_write(&controller, GF_IRQ_REG_DISABLE_ALL, 0u);
    assert(!gf_irq_parent_level(&controller));
    assert(gf_irq_read(&controller, GF_IRQ_REG_STATUS) == 0u);

    gf_irq_set_level(&controller, 31u, true);
    gf_irq_write(&controller, GF_IRQ_REG_ENABLE, 31u);
    assert(gf_irq_read(&controller, GF_IRQ_REG_NUMBER) == 31u);
    gf_irq_set_level(&controller, 32u, true);
    assert(gf_irq_read(&controller, GF_IRQ_REG_STATUS) == 1u);

    puts("PASS: Goldfish interrupt controller tests");
    return 0;
}
