/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef HW_INTC_GOLDFISH_LEGACY_PIC_H
#define HW_INTC_GOLDFISH_LEGACY_PIC_H

#include "hw/sysbus.h"

#define TYPE_GOLDFISH_LEGACY_PIC "goldfish-legacy-pic"
OBJECT_DECLARE_SIMPLE_TYPE(GoldfishLegacyPICState, GOLDFISH_LEGACY_PIC)

struct GoldfishLegacyPICState {
    SysBusDevice parent_obj;
    MemoryRegion iomem;
    qemu_irq parent_irq;
    qemu_irq parent_fiq;
    uint32_t levels;
    uint32_t enabled;
};

#endif
