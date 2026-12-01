#include "goldfish_interrupt.h"

#include <string.h>

static uint32_t count_bits(uint32_t value)
{
    uint32_t count = 0u;

    while (value != 0u) {
        count += value & 1u;
        value >>= 1;
    }
    return count;
}

static uint32_t first_set_bit(uint32_t value)
{
    uint32_t index = 0u;

    while ((value & 1u) == 0u) {
        value >>= 1;
        index++;
    }
    return index;
}

void gf_irq_init(gf_interrupt_controller *controller)
{
    if (controller != NULL) {
        memset(controller, 0, sizeof(*controller));
    }
}

void gf_irq_set_level(gf_interrupt_controller *controller, unsigned int irq, bool high)
{
    uint32_t mask;

    if (controller == NULL || irq >= GF_IRQ_COUNT) {
        return;
    }

    mask = 1u << irq;
    if (high) {
        controller->levels |= mask;
    } else {
        controller->levels &= ~mask;
    }
}

uint32_t gf_irq_read(gf_interrupt_controller *controller, uint32_t offset)
{
    uint32_t pending;

    if (controller == NULL) {
        return 0u;
    }

    pending = controller->levels & controller->enabled;
    switch (offset) {
    case GF_IRQ_REG_STATUS:
        return count_bits(pending);
    case GF_IRQ_REG_NUMBER:
        return pending == 0u ? 0u : first_set_bit(pending);
    default:
        return 0u;
    }
}

void gf_irq_write(gf_interrupt_controller *controller, uint32_t offset, uint32_t value)
{
    if (controller == NULL) {
        return;
    }

    switch (offset) {
    case GF_IRQ_REG_DISABLE_ALL:
        controller->levels = 0u;
        break;
    case GF_IRQ_REG_DISABLE:
        if (value < GF_IRQ_COUNT) {
            controller->enabled &= ~(1u << value);
        }
        break;
    case GF_IRQ_REG_ENABLE:
        if (value < GF_IRQ_COUNT) {
            controller->enabled |= 1u << value;
        }
        break;
    default:
        break;
    }
}

bool gf_irq_parent_level(const gf_interrupt_controller *controller)
{
    return controller != NULL && (controller->levels & controller->enabled) != 0u;
}
