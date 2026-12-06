/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef HW_MISC_GOLDFISH_RANCHU_BATTERY_H
#define HW_MISC_GOLDFISH_RANCHU_BATTERY_H

#include "hw/sysbus.h"

#define TYPE_GOLDFISH_RANCHU_BATTERY "goldfish-ranchu-battery"
OBJECT_DECLARE_SIMPLE_TYPE(GoldfishRanchuBatteryState, GOLDFISH_RANCHU_BATTERY)

struct GoldfishRanchuBatteryState {
    SysBusDevice parent_obj;
    MemoryRegion iomem;
    qemu_irq irq;
    uint32_t int_status;
    uint32_t int_enable;
};

#endif
