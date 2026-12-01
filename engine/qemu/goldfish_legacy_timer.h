/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef HW_TIMER_GOLDFISH_LEGACY_TIMER_H
#define HW_TIMER_GOLDFISH_LEGACY_TIMER_H

#include "hw/sysbus.h"

#define TYPE_GOLDFISH_LEGACY_TIMER "goldfish-legacy-timer"
OBJECT_DECLARE_SIMPLE_TYPE(GoldfishLegacyTimerState, GOLDFISH_LEGACY_TIMER)

struct GoldfishLegacyTimerState {
    SysBusDevice parent_obj;
    MemoryRegion iomem;
    QEMUTimer *alarm_timer;
    qemu_irq irq;
    uint64_t latched_time;
    uint64_t alarm_time;
    bool alarm_armed;
};

#endif
