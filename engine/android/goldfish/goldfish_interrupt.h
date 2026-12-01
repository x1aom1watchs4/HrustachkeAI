#ifndef WEARCORE_GOLDFISH_INTERRUPT_H
#define WEARCORE_GOLDFISH_INTERRUPT_H

#include <stdbool.h>
#include <stdint.h>

enum {
    GF_IRQ_REG_STATUS = 0x00,
    GF_IRQ_REG_NUMBER = 0x04,
    GF_IRQ_REG_DISABLE_ALL = 0x08,
    GF_IRQ_REG_DISABLE = 0x0c,
    GF_IRQ_REG_ENABLE = 0x10,
    GF_IRQ_COUNT = 32
};

typedef struct gf_interrupt_controller {
    uint32_t levels;
    uint32_t enabled;
} gf_interrupt_controller;

void gf_irq_init(gf_interrupt_controller *controller);
void gf_irq_set_level(gf_interrupt_controller *controller, unsigned int irq, bool high);
uint32_t gf_irq_read(gf_interrupt_controller *controller, uint32_t offset);
void gf_irq_write(gf_interrupt_controller *controller, uint32_t offset, uint32_t value);
bool gf_irq_parent_level(const gf_interrupt_controller *controller);

#endif
